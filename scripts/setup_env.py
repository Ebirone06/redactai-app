from pathlib import Path
from config import DATA_DIR, LOG_DIR, MEMORY_DIR, MODEL_DIR

def setup_environment():

    folders = [
        DATA_DIR,
        LOG_DIR,
        MEMORY_DIR,
        MODEL_DIR
    ]

    for folder in folders:
        Path(folder).mkdir(parents=True, exist_ok=True)

    print("Environment setup complete")


if __name__ == "__main__":
    setup_environment()