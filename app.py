import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from hashlib import sha256
from math import isfinite
from dataclasses import dataclass, field
from pathlib import PurePath
from secrets import token_urlsafe
from time import monotonic
from threading import Event
from typing import Literal

import pymupdf as fitz
import regex
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from config import BASE_DIR
from core.detection.registry import EntityRegistry, ScanOptions
from core.pdf.processing import (
    ScanCancelled, audit_report, ocr_directory, open_pdf, redact_pdf, scan_pdf, verify_pdf,
)


@asynccontextmanager
async def lifespan(_app):
    async def expire_documents():
        while True:
            await asyncio.sleep(60)
            prune_jobs()

    sweeper = asyncio.create_task(expire_documents())
    try:
        yield
    finally:
        sweeper.cancel()
        await asyncio.gather(sweeper, return_exceptions=True)


app = FastAPI(lifespan=lifespan)
app.mount("/web", StaticFiles(directory=BASE_DIR / "web"), name="web")
registry = EntityRegistry()
SESSION_COOKIE = "jesuspdf_session"
MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_PAGES = 500
MAX_JOB_BYTES = 192 * 1024 * 1024
JOB_TTL = 30 * 60
MAX_JOBS = 32
MAX_REVIEW_BYTES = 2 * 1024 * 1024
REVIEW_REVISION_HEADER = "X-Review-Revision"
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


@dataclass
class DocumentJob:
    id: str
    owner: str
    name: str
    source: bytes
    pages: int
    profiles: list
    categories: list
    policy_version: str
    hits: list
    warnings: list
    ocr_pages: int
    touched: float = field(default_factory=monotonic)
    output: bytes | None = None
    audit: dict | None = None
    exporting: bool = False
    revision: str = field(default_factory=lambda: token_urlsafe(18))
    review: bytes | None = None
    export_attempt: str | None = None


@dataclass
class ScanProgress:
    owner: str
    pages: tuple[int, int] = (0, 0)
    cancelled: Event = field(default_factory=Event)

    def update(self, scanned, total):
        if self.cancelled.is_set():
            raise ScanCancelled
        self.pages = scanned, total


scans: dict[str, ScanProgress] = {}
# Serialize native PDF work in one worker and keep HTTP status/cancellation responsive.
pdf_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="jesuspdf")
jobs: OrderedDict[str, DocumentJob] = OrderedDict()


class Region(BaseModel):
    page: int = Field(ge=0)
    box: tuple[float, float, float, float]


class ReviewDecision(BaseModel):
    id: int = Field(ge=0)
    status: Literal["accepted", "rejected", "pending"]
    region: Region | None = None


class ReviewChoices(BaseModel):
    decisions: list[ReviewDecision] = Field(default_factory=list, max_length=20_000)
    manual: list[Region] = Field(default_factory=list, max_length=1000)


def job_bytes(job):
    return len(job.source) + len(job.output or b"") + len(job.review or b"")


def prune_jobs(keep=None):
    now = monotonic()
    for job_id, job in list(jobs.items()):
        if now - job.touched > JOB_TTL and job_id != keep:
            del jobs[job_id]
    size = sum(job_bytes(job) for job in jobs.values())
    while len(jobs) > MAX_JOBS or size > MAX_JOB_BYTES:
        job_id = next((key for key in jobs if key != keep), None)
        if job_id is None:
            break
        job = jobs.pop(job_id)
        size -= job_bytes(job)


def get_job(request, job_id):
    prune_jobs()
    owner = request.cookies.get(SESSION_COOKIE)
    job = jobs.get(job_id) if job_id else next(
        (job for job in reversed(jobs.values()) if job.owner == owner), None
    )
    if job is None or job.owner != owner:
        raise HTTPException(404, "Document is unavailable in this browser session")
    job.touched = monotonic()
    jobs.move_to_end(job.id)
    return job


def check_origin(request):
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "Browser requests must come from JesusPdf")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site requests are disabled")


async def run_pdf_task(function, *args):
    return await asyncio.get_running_loop().run_in_executor(pdf_worker, partial(function, *args))


def session_owner(request):
    token = request.cookies.get(SESSION_COOKIE, "")
    return token if regex.fullmatch(r"[A-Za-z0-9_-]{43}", token) else token_urlsafe(32)


def set_session(response, request, owner):
    response.set_cookie(
        SESSION_COOKIE, owner, httponly=True, samesite="strict",
        secure=request.url.scheme == "https",
    )
    return response


@app.get("/session")
async def prepare_session(request: Request):
    return set_session(Response(status_code=204, headers=NO_STORE), request, session_owner(request))


def get_scan(request, scan_id):
    scan = scans.get(scan_id)
    if scan is None or scan.owner != request.cookies.get(SESSION_COOKIE):
        raise HTTPException(404, "Scan is unavailable in this browser session")
    return scan


@app.get("/scan/{scan_id}")
async def scan_status(request: Request, scan_id: str):
    completed, total = get_scan(request, scan_id).pages
    return JSONResponse({"completed": completed, "total": total}, headers=NO_STORE)


@app.delete("/scan/{scan_id}")
async def cancel_scan(request: Request, scan_id: str):
    check_origin(request)
    get_scan(request, scan_id).cancelled.set()
    return Response(status_code=204, headers=NO_STORE)


def perform_scan(source, entities, risks, use_ocr, progress):
    try:
        doc = open_pdf(source)
    except (ValueError, RuntimeError, fitz.mupdf.FzErrorBase):
        raise HTTPException(422, "First save an unencrypted, readable copy of this PDF") from None
    try:
        with doc:
            pages = len(doc)
            if pages > MAX_PAGES:
                raise HTTPException(413, "PDF exceeds the 500 page limit")
            hits, warnings, ocr_pages = scan_pdf(doc, entities, risks, use_ocr, progress.update)
    except ScanCancelled:
        raise HTTPException(409, "Scan cancelled") from None
    except (ValueError, RuntimeError, fitz.mupdf.FzErrorBase):
        raise HTTPException(422, "Scanning could not be completed for this PDF") from None
    if len(hits) > 20_000:
        raise HTTPException(413, "Too many detections. Select fewer categories or split the PDF.")
    return pages, hits, warnings, ocr_pages


@app.middleware("http")
async def request_limits(request, call_next):
    if request.method == "POST" and request.url.path == "/upload":
        length = request.headers.get("content-length")
        if length and (not length.isdecimal() or int(length) > MAX_PDF_BYTES + 1024 * 1024):
            return JSONResponse({"detail": "Upload exceeds the size limit"}, status_code=413, headers=NO_STORE)
    response = await call_next(request)
    cache_control = "no-cache" if request.url.path.startswith("/web/") else "no-store"
    response.headers.setdefault("Cache-Control", cache_control)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


def public_hit(index, hit):
    public = {key: hit[key] for key in (
        "type", "label", "category", "profiles", "risk", "confidence", "method", "target", "page", "bbox", "locations", "suggested"
    )}
    return {**public, "id": index, "entity": "••••••", "review_status": "pending", "redaction_status": "pending"}


@app.get("/registry")
async def get_registry():
    return {**registry.catalog(), "ocr_available": bool(ocr_directory())}


@app.post("/upload")
async def upload_pdf(
    request: Request,
    file: UploadFile = File(...),
    settings: str | None = Form(None),
    scan_id: str | None = Form(None),
):
    check_origin(request)
    if settings and len(settings) > 32_000:
        raise HTTPException(413, "Profile settings are too large")
    try:
        options = ScanOptions.model_validate_json(settings) if settings is not None else None
        entities = registry.select(options)
        if options:
            for rule in options.custom:
                if rule.method == "regex":
                    regex.compile(rule.pattern)
    except (ValidationError, ValueError, regex.error):
        raise HTTPException(422, "Invalid profile settings or custom pattern") from None
    try:
        source = await file.read(MAX_PDF_BYTES + 1)
    finally:
        await file.close()
    if len(source) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDF exceeds the 32 MiB size limit")
    if b"%PDF-" not in source[:1024]:
        raise HTTPException(422, "Upload a PDF file")
    risks = set(options.risk_levels) if options is not None else {"L1", "L2", "L3", "L4"}
    owner = session_owner(request)
    scan_id = scan_id or token_urlsafe(20)
    if not regex.fullmatch(r"[A-Za-z0-9_-]{16,50}", scan_id) or scan_id in scans:
        raise HTTPException(422, "Invalid or duplicate scan ID")
    if len(scans) >= 4:
        raise HTTPException(429, "The scan queue is full. Try again when another scan finishes.")
    progress = ScanProgress(owner)
    scans[scan_id] = progress
    try:
        pages, hits, warnings, ocr_pages = await run_pdf_task(
            perform_scan, source, entities, risks, bool(options and options.ocr), progress,
        )
    finally:
        scans.pop(scan_id, None)
    name = PurePath((file.filename or "document.pdf").replace("\\", "/")).name[:200]
    job = DocumentJob(
        token_urlsafe(18), owner, name, source, pages, options.profiles if options else [],
        sorted({entity["category"] for entity in entities.values()} | set(options.categories if options else [])),
        registry.version, hits, warnings, ocr_pages,
    )
    jobs[job.id] = job
    prune_jobs(keep=job.id)
    reply = JSONResponse({"id": job.id, "entities_found": len(hits), "warnings": warnings}, headers=NO_STORE)
    return set_session(reply, request, owner)


@app.get("/entities")
async def get_entities(request: Request, job_id: str | None = None):
    try:
        job = get_job(request, job_id)
    except HTTPException:
        if job_id is None:
            return JSONResponse([], headers=NO_STORE)
        raise
    return JSONResponse([public_hit(index, hit) for index, hit in enumerate(job.hits)], headers=NO_STORE)


@app.get("/document")
async def describe_document(request: Request, job_id: str):
    job = get_job(request, job_id)
    return JSONResponse({
        "name": job.name, "pages": job.pages, "profiles": job.profiles, "warnings": job.warnings,
        "ocr_pages": job.ocr_pages,
    }, headers=NO_STORE)


def require_review_revision(request, job, *, required=False):
    revision = request.headers.get(REVIEW_REVISION_HEADER)
    if (required or job.review is not None or revision is not None) and revision != job.revision:
        raise HTTPException(409, "The document review changed. Review the latest revision.")


def review_snapshot(job):
    selection = ReviewChoices.model_validate_json(job.review).model_dump(mode="json") if job.review else None
    return JSONResponse({"revision": job.revision, "selection": selection}, headers=NO_STORE)


@app.get("/review")
async def read_review(request: Request, job_id: str):
    return review_snapshot(get_job(request, job_id))


@app.put("/review")
async def update_review(request: Request, job_id: str):
    check_origin(request)
    require_review_revision(request, get_job(request, job_id), required=True)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_REVIEW_BYTES:
            raise HTTPException(413, "Document review is too large")
        body.extend(chunk)
    try:
        selection = ReviewChoices.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "Invalid document review") from None

    # The body read may have yielded to another update or verification.
    job = get_job(request, job_id)
    require_review_revision(request, job, required=True)
    decisions = {item.id: item for item in selection.decisions}
    if len(decisions) != len(selection.decisions) or any(index >= len(job.hits) for index in decisions):
        raise HTTPException(422, "Review choices contain invalid detection IDs")
    regions = [*selection.manual]
    for index, item in decisions.items():
        if item.region is not None:
            if job.hits[index]["target"] != "region":
                raise HTTPException(422, "Only page regions can be edited")
            regions.append(item.region)
    for item in regions:
        left, top, right, bottom = item.box
        if (item.page >= job.pages or not all(isfinite(value) for value in item.box)
                or left >= right or top >= bottom):
            raise HTTPException(422, "Review choices contain invalid regions")
    review = selection.model_dump_json().encode()
    if len(review) > MAX_REVIEW_BYTES:
        raise HTTPException(413, "Document review is too large")
    if job.review != review:
        job.review = review
        job.revision = token_urlsafe(18)
        job.export_attempt = None
        job.output = None
        job.audit = None
        prune_jobs(keep=job.id)
    return JSONResponse({"revision": job.revision}, headers=NO_STORE)


@app.get("/preview")
async def preview(request: Request, job_id: str, page: int):
    job = get_job(request, job_id)
    if not 0 <= page < job.pages:
        raise HTTPException(422, "Page is outside the document")
    try:
        png, matrix, width, height = await run_pdf_task(render_preview, job.source, page)
    except (ValueError, RuntimeError, fitz.mupdf.FzErrorBase):
        raise HTTPException(422, "The page could not be rendered") from None
    return Response(png, media_type="image/png", headers={
        **NO_STORE, "X-Page-Width": str(width), "X-Page-Height": str(height),
        "X-Page-Rotation-Matrix": ",".join(map(str, matrix)),
    })


def render_preview(source, page):
    with open_pdf(source) as doc:
        pdf_page = doc[page]
        scale = min(2, 1400 / max(pdf_page.rect.width, pdf_page.rect.height))
        png = pdf_page.get_pixmap(matrix=fitz.Matrix(scale, scale), annots=True).tobytes("png")
        matrix = tuple(pdf_page.rotation_matrix)
        width, height = pdf_page.rect.width, pdf_page.rect.height
    return png, matrix, width, height


def region_target(doc, region):
    if region.page >= len(doc):
        raise HTTPException(422, "Page is outside the document")
    page = doc[region.page]
    rect = fitz.Rect(region.box)
    bounds = page.rect * page.derotation_matrix
    if not rect.is_valid or rect.is_empty or rect.is_infinite or not bounds.contains(rect):
        raise HTTPException(422, "Redaction area must be inside the displayed page")
    bbox = tuple(rect)
    return {"page": region.page, "bbox": bbox, "locations": [(region.page, bbox)]}


def manual_hit(doc, region):
    return {
        **region_target(doc, region), "type": "MANUAL", "label": "Manual region",
        "category": "PII", "risk": "L2", "confidence": 1, "method": "manual",
        "target": "region", "entity": "",
    }


@app.post("/redact")
async def redact(request: Request, selected: ReviewChoices | list[bool] = Body(...), job_id: str | None = None):
    check_origin(request)
    job = get_job(request, job_id)
    require_review_revision(request, job)
    if job.exporting:
        raise HTTPException(409, "An export is already in progress")
    if job.review is not None:
        if not isinstance(selected, ReviewChoices) or selected.model_dump_json().encode() != job.review:
            raise HTTPException(409, "Save the current review before requesting verification.")
    else:
        # Existing API clients can still submit a complete review in one request.
        job.revision = token_urlsafe(18)

    revision = job.revision
    attempt = job.export_attempt = token_urlsafe(18)
    job.output = None
    job.audit = None
    job.exporting = True
    try:
        output, report = await run_pdf_task(perform_export, job, selected)
    finally:
        job.exporting = False
    if jobs.get(job.id) is not job or job.revision != revision or job.export_attempt != attempt:
        raise HTTPException(409, "The document review changed during verification.")

    verification = report["verification"]
    job.audit = report
    if verification["passed"]:
        job.output = output
        prune_jobs(keep=job.id)
    return JSONResponse({
        "status": "redacted" if verification["passed"] else "verification_failed",
        "verification": verification,
        "verification_record": export_status(job),
    }, status_code=200 if verification["passed"] else 422, headers=NO_STORE)


def perform_export(job, selected):
    if isinstance(selected, list):
        if len(selected) != len(job.hits):
            raise HTTPException(422, "Provide one selection per detection")
        selected = ReviewChoices(decisions=[
            ReviewDecision(id=index, status="accepted" if value else "rejected")
            for index, value in enumerate(selected)
        ])
    review = {decision.id: decision for decision in selected.decisions}
    if len(review) != len(selected.decisions) or any(index >= len(job.hits) for index in review):
        raise HTTPException(422, "Review choices contain invalid detection IDs")
    accepted = []
    rejected = 0
    with open_pdf(job.source) as doc:
        for index, decision in review.items():
            if decision.status == "rejected":
                rejected += 1
            if decision.status != "accepted":
                continue
            hit = job.hits[index]
            if decision.region is not None:
                if hit["target"] != "region":
                    raise HTTPException(422, "Only page regions can be edited")
                hit = {**hit, **region_target(doc, decision.region)}
            accepted.append(hit)
        accepted.extend(manual_hit(doc, item) for item in selected.manual)
    unresolved = sum(index not in review or review[index].status == "pending" for index in range(len(job.hits)))
    if unresolved:
        raise HTTPException(422, "Accept or reject every detection before exporting")
    try:
        output, image_digests = redact_pdf(job.source, accepted)
        if len(output) > 2 * MAX_PDF_BYTES:
            raise HTTPException(413, "The redacted PDF exceeds the download size limit")
        verification = verify_pdf(output, accepted, image_digests)
    except (ValueError, RuntimeError, fitz.mupdf.FzErrorBase):
        raise HTTPException(422, "Redaction or verification could not be completed") from None
    return output, audit_report(job, output, accepted, rejected, unresolved, verification)


def matches_export_reference(job, revision, attempt):
    return ((revision is None or revision == job.revision)
            and (attempt is None or attempt == job.export_attempt))


def verified_output(job):
    data = job.output
    if (data is None or job.export_attempt is None or job.audit is None
            or not job.audit["verification"]["passed"]
            or sha256(data).hexdigest() != job.audit["redacted_sha256"]):
        return None
    return data


def export_status(job):
    data = verified_output(job)
    state = "VERIFIED" if data is not None else "REVIEW_REQUIRED"
    if job.exporting and job.export_attempt is not None:
        state = "RUNNING"
    elif job.audit is not None and not job.audit["verification"]["passed"]:
        state = "FAILED"
    return {
        "state": state,
        "document_revision": job.revision,
        "verification_id": job.export_attempt,
        "artifact_sha256": job.audit["redacted_sha256"] if data is not None else None,
        "download_authorized": data is not None,
    }


@app.get("/verification")
async def verification_status(request: Request, job_id: str):
    return JSONResponse(export_status(get_job(request, job_id)), headers=NO_STORE)


@app.get("/download")
async def download(request: Request, job_id: str | None = None,
                   revision: str | None = None, attempt: str | None = None):
    job = get_job(request, job_id)
    data = verified_output(job) if matches_export_reference(job, revision, attempt) else None
    if data is None:
        raise HTTPException(404, "No verified redacted PDF is available")
    return Response(data, media_type="application/pdf", headers={
        **NO_STORE, "Content-Disposition": 'attachment; filename="redacted.pdf"',
    })


@app.get("/audit")
async def audit(request: Request, job_id: str, revision: str | None = None, attempt: str | None = None):
    job = get_job(request, job_id)
    if not matches_export_reference(job, revision, attempt) or job.audit is None:
        raise HTTPException(404, "No audit report is available")
    status = export_status(job)
    if job.audit["verification"]["passed"] and not status["download_authorized"]:
        raise HTTPException(404, "No audit report is available")
    return JSONResponse({**job.audit, "verification_record": status}, headers={
        **NO_STORE, "Content-Disposition": 'attachment; filename="redaction-audit.json"',
    })


@app.delete("/document")
async def delete_document(request: Request, job_id: str):
    check_origin(request)
    job = get_job(request, job_id)
    if REVIEW_REVISION_HEADER in request.headers:
        require_review_revision(request, job)
    del jobs[job.id]
    return Response(status_code=204, headers=NO_STORE)
