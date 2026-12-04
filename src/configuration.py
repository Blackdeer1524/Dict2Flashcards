"""Application configuration, retaining the existing on-disk schema."""

from .consts.paths import CONFIGURATIONS_DIR
from .plugins_management.config_management import LoadableConfig

AUDIO_MODES = [
    "off",
    "first_default_audio",
    "all_default_audios",
    "first_available_audio",
    "first_available_audio_source",
    "all",
]

VALIDATION_SCHEME = {
    "scrappers": {
        "word": {
            "type": ("web", [str], ["web", "local", "chain"]),
            "name": ("cambridge", [str], []),
        },
        "sentence": {
            "type": ("web", [str], ["web", "chain"]),
            "name": ("sentencedict", [str], []),
        },
        "image": {
            "type": ("web", [str], ["web", "chain"]),
            "name": ("google", [str], []),
        },
        "audio": {
            "type": ("web", [str], ["default", "web", "local", "chain"]),
            "name": ("forvo", [str], []),
        },
    },
    "anki": {"deck": ("", [str], []), "field": ("", [str], [])},
    "directories": {
        "media_dir": ("", [str], []),
        "last_open_file": ("", [str], []),
        "last_save_dir": ("", [str], []),
    },
    "app": {
        "theme": ("dark", [str], []),
        "main_window_geometry": ("500x800+0+0", [str], []),
        "language_package": ("eng", [str], []),
        "audio_autochoose_mode": ("first_available_audio_source", [str], AUDIO_MODES),
    },
    "image_search": {
        "starting_position": ("+0+0", [str], []),
        "saving_image_width": (300, [int, type(None)], []),
        "saving_image_height": (None, [int, type(None)], []),
        "max_request_tries": (1, [int], []),
        "timeout": (1, [int, float], []),
        "show_image_width": (250, [int, type(None)], []),
        "show_image_height": (None, [int, type(None)], []),
        "n_images_in_row": (3, [int], []),
        "n_rows": (2, [int], []),
    },
    "extern_sentence_placer": {"n_sentences_per_batch": (5, [int], [])},
    "extern_audio_placer": {"n_audios_per_batch": (5, [int], [])},
    "web_audio_downloader": {
        "timeout": (1, [int], []),
        "request_delay": (3000, [int], []),
    },
    "deck": {
        "tags_hierarchical_pref": ("", [str], []),
        "saving_format": ("anki_package", [str], []),
        "card_processor": ("Anki", [str], []),
    },
}


def load_configuration():
    return LoadableConfig(
        validation_scheme=VALIDATION_SCHEME,
        docs="",
        config_location=str(CONFIGURATIONS_DIR),
    )


SECTION_DOCS = {
    "image_search": "\n        timeout\n            Image request timeout\n            type: integer | float\n            default: 1\n\n        max_request_tries\n            Max image request retries per <Show more> rotation\n            type: integer\n            default: 5\n\n        n_images_in_row\n            Maximum images in one row per <Show more> rotation\n            type: integer\n            default: 3\n\n        n_rows\n            Maximum number of rows per <Show more> rotation\n            type: integer\n            default: 2\n\n        show_image_width\n            Maximum button image width to which image would be scaled\n            type: integer | null\n            no scaling if null\n            default: 250\n\n        show_image_height\n            Maximum button image height to which image would be scaled\n            type: integer | null\n            no scaling if null\n\n        saving_image_width\n            Maximum saving image width to which image would be scaled\n            type: integer | null\n            no scaling if null\n            default: 300\n\n        saving_image_height\n            Maximum saving image height to which image would be scaled\n            type: integer | null\n            no scaling if null\n        ",
    "web_audio_downloader": "\n        timeout:\n            Audio file request timeout\n            type: integer    \n            default: 1\n\n        request_delay:\n            [Bulk donwload only] Delay between each request in milliseconds\n            type: integer\n            default: 3000\n        ",
    "extern_audio_placer": "\n        n_audios_per_batch:\n            A number of external-source audios that would be placed per button click\n            type: integer    \n            default: 5\n        ",
    "extern_sentence_placer": "\n        n_sentences_per_batch:\n            A number of external-source sentences that would be placed per button click\n            type: integer    \n            default: 5\n        ",
}
