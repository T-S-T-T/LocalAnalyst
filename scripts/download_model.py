"""Download a GGUF model file into ./models with huggingface_hub (no Ollama needed).

    python scripts/download_model.py
    python scripts/download_model.py --repo OWNER/REPO --file NAME.gguf

The default is SmolLM3-3B (Apache 2.0) at 4-bit, about 1.9 GB. The download resumes if it is
interrupted. The models/ folder is ignored by git.
"""

import argparse
from pathlib import Path

DEFAULT_REPO = "bartowski/HuggingFaceTB_SmolLM3-3B-GGUF"
DEFAULT_FILE = "HuggingFaceTB_SmolLM3-3B-Q4_K_M.gguf"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=DEFAULT_REPO, help="Hugging Face repo id")
    parser.add_argument("--file", default=DEFAULT_FILE, help="GGUF file name inside the repo")
    parser.add_argument("--local-dir", type=Path, default=Path("models"))
    args = parser.parse_args()

    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        raise SystemExit('huggingface_hub is missing. Run: pip install -e ".[models]"') from None

    args.local_dir.mkdir(parents=True, exist_ok=True)
    path = hf_hub_download(repo_id=args.repo, filename=args.file, local_dir=args.local_dir)
    print(f"Saved to {path}")


if __name__ == "__main__":
    main()
