from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "data"
LOG_DIR = DATA_DIR / "logs"
MEMORY_DIR = DATA_DIR / "memory"

MODEL_DIR = DATA_DIR / "models"
NLP_MODEL = "en_core_web_sm"

LOG_FILE = LOG_DIR / "app.log"

INPUT_SAMPLE_DIR = BASE_DIR / "samples" / "input_pdfs"
OUTPUT_SAMPLE_DIR = BASE_DIR / "samples" / "output_pdfs"