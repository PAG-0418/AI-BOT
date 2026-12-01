"""python -m oasis.index [--document deluxe] — never indexes files/ or at_data."""
import argparse
import json
from .config import Settings
from .knowledge import load_knowledge
from .providers import OllamaProviders
from .store import index_documents


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--document", action="append")
    args = parser.parse_args()
    settings = Settings.load(indexer=True)
    _, chunks = load_knowledge(settings.kb_path)
    print(json.dumps(index_documents(settings, OllamaProviders(settings), chunks, args.document), indent=2))


if __name__ == "__main__":
    main()
