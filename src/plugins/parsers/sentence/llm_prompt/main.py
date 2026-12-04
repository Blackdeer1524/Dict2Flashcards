"""Return an LLM prompt as one sentence, using the current word and definition."""
import json
import os

from .. import config_management, parsers_return_types
from src.app_utils.sentence_parsing import sentence_batches
from src.consts import CardFields as F

FILE_PATH = os.path.split(os.path.dirname(__file__))[-1]
_CONF_VALIDATION_SCHEME = {"sentence_count": (5, [int], [])}
_CONF_DOCS = """
sentence_count:
    Number of example sentences to request in the prompt (a positive integer).
    The plugin itself returns one prompt, not generated sentences.
    default value: 5
"""
config = config_management.LoadableConfig(config_location=os.path.dirname(__file__),
                                          validation_scheme=_CONF_VALIDATION_SCHEME,
                                          docs=_CONF_DOCS)


def get(word: str, card_data: dict) -> parsers_return_types.SENTENCE_SCRAPPER_RETURN_T:
    word = word.strip()
    if not word:
        return [], f"[{FILE_PATH}] Enter a word for the sentence prompt."
    definition = card_data.get(F.definition, "").strip()
    if not definition:
        return [], f"[{FILE_PATH}] Enter a definition so the prompt targets a specific meaning."
    count = config["sentence_count"]
    if count < 1:
        return [], f"[{FILE_PATH}] sentence_count must be a positive integer."
    prompt = (
        f"Write {count} natural example sentences using the target word in its original language.\n\n"
        f"Target word: {json.dumps(word, ensure_ascii=False)}\n"
        f"Definition: {definition}\n\n"
        "Use the target word (or a grammatically appropriate inflection) in every sentence. "
        "Use exactly the meaning given in the definition, and make that meaning clear from context. "
        "Use varied everyday contexts and avoid other meanings of the word.\n"
        "Return only the sentences, one per line, without numbering, translations, or explanations."
    )
    return (yield from sentence_batches([prompt]))
