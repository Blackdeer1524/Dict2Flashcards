import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import pytest

from src.app_utils.cards import Card
from src.consts import ParserType, TypedParserName
from src.plugins_loading.chaining import CardGeneratorsChain, ChainOfGenerators
from src.plugins_loading.wrappers import (
    BatchGeneratorWrapper,
    ExternalDataGenerator,
    WebCardGenerator,
)
from conftest import MemoryConfig


def test_word_chain_first_found_and_empty_filtered_result(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "src.plugins_loading.chaining.CHAIN_WORD_PARSERS_DATA_DIR", tmp_path
    )
    calls = []

    def make(name, cards, error=""):
        def define(word):
            calls.append(name)
            return cards, error

        return WebCardGenerator(define, name, MemoryConfig({}, ""), "")

    parsers = {
        "empty": make("empty", []),
        "match": make("match", [{"word": "found"}]),
        "extra": make("extra", [{"word": "unwanted"}]),
    }
    data = {
        "chain": {
            "chain": [TypedParserName(ParserType.web, name) for name in parsers],
            "config_name": "chain.json",
        }
    }
    chain = CardGeneratorsChain("chain", data, lambda info, _: parsers[info.name])
    chain.config["query type"] = "first found"
    result = chain.get("word")
    assert calls == ["empty", "match"]
    assert result[-1].result[0]["word"] == "found"
    parsers["empty"] = make("empty", [], "error")
    data["chain"]["chain"] = [TypedParserName(ParserType.web, "empty")]
    chain = CardGeneratorsChain("chain", data, lambda info, _: parsers[info.name])
    chain.config["query type"] = "first found"
    chain.config["error verbosity"] = "if found"
    assert chain.get("word") == []


def test_batch_chain_keeps_paging_last_source(tmp_path):
    def generate(word, card_data):
        size = yield
        remaining = list(range(5))
        while remaining:
            items, remaining = remaining[:size], remaining[size:]
            if not remaining:
                return items, ""
            size = yield items, ""

    parser = BatchGeneratorWrapper(
        ParserType.web, "source", MemoryConfig({}, ""), generate
    )
    data = {
        "chain": {
            "chain": [TypedParserName(ParserType.web, "source")],
            "config_name": "batch.json",
        }
    }
    chain = ChainOfGenerators("chain", data, str(tmp_path), lambda info, _: parser)
    external = ExternalDataGenerator(chain)
    args = {"word": "word", "card_data": {}}
    assert external.get(2, **args)[0].result == [0, 1]
    assert external.get(2, **args)[0].result == [2, 3]
    assert external.get(2, **args)[0].result == [4]
    assert external.get(2, **args) is None


@pytest.mark.parametrize("include_second_source", [False, True])
def test_nested_image_chain_accepts_only_word(tmp_path, include_second_source):
    def generate(word):
        size = yield
        remaining = [f"https://example.test/{word}/{i}.png" for i in range(3)]
        while len(remaining) > size:
            result, remaining = remaining[:size], remaining[size:]
            size = yield result, ""
        return remaining, ""

    parser = BatchGeneratorWrapper(
        ParserType.web, "images", MemoryConfig({}, ""), generate
    )
    data = {
        "inner": {
            "chain": [TypedParserName(ParserType.web, "images")],
            "config_name": "inner.json",
        },
        "outer": {
            "chain": [TypedParserName(ParserType.chain, "inner")],
            "config_name": "outer.json",
        },
    }
    if include_second_source:
        data["outer"]["chain"].append(TypedParserName(ParserType.web, "images"))

    def getter(info, chain_data):
        if info.parser_t == ParserType.chain:
            return ChainOfGenerators(info.name, chain_data, str(tmp_path), getter)
        return parser

    external = ExternalDataGenerator(
        getter(TypedParserName(ParserType.chain, "outer"), data)
    )
    results = []
    while (batch := external.get(1, word="test")) is not None:
        results.extend(url for group in batch for url in group.result)
    assert results == [f"https://example.test/test/{i}.png" for i in range(3)] * (
        2 if include_second_source else 1
    )


def test_session_image_fetch_preserves_plugin_signature(window):
    window.plugins.image_action = lambda word: [f"https://example.test/{word}.png"]
    result = window.session.fetch(
        "image", window.session.generators["image"], "test", {"word": "unused"}, 1
    )
    assert result[0].result == ["https://example.test/test.png"]


def test_builtin_plugins_and_exports_without_tk_or_gi(tmp_path):
    # Imports of bundled plugins create configuration files. Isolate that behavior
    # from both the user's configs and the working tree.
    project = Path(__file__).resolve().parents[1]
    shutil.copytree(
        project / "src",
        tmp_path / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.json"),
    )
    script = r"""
import importlib.abc
import json
import sys
import zipfile
from pathlib import Path
class BlockLegacy(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('tkinter', 'gi', 'tkinterdnd2', 'playsound', 'bindglobal'):
            raise AssertionError('Legacy toolkit imported: ' + fullname)
sys.meta_path.insert(0, BlockLegacy())
from PySide6.QtWidgets import QApplication
application = QApplication([])
from src.plugins_loading.factory import loaded_plugins as plugins
from src.configuration import load_configuration
from src.app_layout import App
from src.app_utils.decks import CardStatus, SavedDataDeck as S
from src.consts import ParserType, TypedParserName
from src.consts.paths import ROOT_DIR
from src.plugins_loading.wrappers import ExternalDataGenerator
from unittest.mock import Mock, patch
assert 'llm_prompt' in plugins.web_sent_parsers.loaded
prompt_generator = ExternalDataGenerator(plugins.get_sentence_parser(TypedParserName(ParserType.web, 'llm_prompt'), {}))
prompt_result = prompt_generator.get(1, word='bank', card_data={'definition': 'the land beside a river'})
assert len(prompt_result[0].result) == 1
assert 'Definition: the land beside a river' in prompt_result[0].result[0]
config = load_configuration()
root = Path(ROOT_DIR)
for name, module in tuple(sys.modules.items()):
    if name.startswith('src.plugins.') and name.endswith('.main') and hasattr(module, 'config'):
        relative = Path(module.__file__).parent.relative_to(root / 'src/plugins')
        expected = root / 'configurations/plugins' / relative / 'config.json'
        assert Path(module.config._conf_file_path) == expected, name
        assert expected.is_file(), name
assert not list((root / 'src/plugins').rglob('config.json'))
deck = root / 'input.json'
deck.write_text(json.dumps([['[custom]', {'word': 'first', 'examples': ['sentence']}]]))
config['directories'] = {'media_dir': str(root), 'last_open_file': str(deck), 'last_save_dir': str(root)}
config['scrappers']['audio'] = {'type': 'default', 'name': ''}
window = App(config=config, start_hotkeys=False)
assert window.editor.word.text() == 'first'
image_pages = {
    'google': '<div class="rg_meta">{"ou": "https://example.test/google.png"}</div>',
    'gettyimages': '<div class="GalleryItems-module__searchContent"><div class="MosaicAsset-module__galleryMosaicAsset"><a class="MosaicAsset-module__link" href="/photos/test/123"><img src="https://media.gettyimages.com/id/123/photo/test.jpg?s=612x612&amp;c=signature"></a></div></div>',
}
expected_images = {'google': 'https://example.test/google.png',
                   'gettyimages': 'https://media.gettyimages.com/id/123/photo/test.jpg?s=612x612&c=signature'}
for name, html in image_pages.items():
    response = Mock(text=html, content=html.encode())
    with patch('requests.get', return_value=response):
        generator = ExternalDataGenerator(plugins.get_image_parser(TypedParserName(ParserType.web, name), {}))
        assert generator.get(1, word='test')[0].result == [expected_images[name]]
assert set(plugins.deck_saving_formats.loaded) == {'csv', 'json_deck_cards', 'json_deck_audio', 'anki_package'}
assert set(plugins.themes.loaded) == {'dark', 'bright'}
assert set(plugins.language_packages.loaded) == {'eng', 'ru'}
for language in plugins.language_packages.loaded:
    assert plugins.get_language_package(language).word_text_placeholder
saved = S()
saved.append(CardStatus.ADD, {'word': 'test', 'definition': 'definition', 'examples': ['sentence'], 'tags': {'nested': {'level': 'B1'}},
    'additional': {'user_tags': 'custom_tag', 'hierarchical_prefix': 'prefix',
        'local_images': ['existing.png'], 'audio_data': {'audio_src_type': ['local'],
            'audio_src': ['existing.mp3'], 'audio_saving_paths': ['existing.mp3']}}})
processor = plugins.get_card_processor('Anki')
for name in plugins.deck_saving_formats.loaded:
    plugins.get_deck_saving_formats(name).save(saved, CardStatus.ADD, str(root / name),
        processor.get_card_image_name, processor.get_card_audio_name)
assert json.loads((root / 'json_deck_cards.json').read_text())[0]['word'] == 'test'
assert json.loads((root / 'json_deck_audio.json').read_text())[0]['audio_src'] == ['existing.mp3']
assert 'test' in (root / 'csv.csv').read_text()
assert 'prefix::custom_tag' in (root / 'csv.csv').read_text()
assert 'prefix::nested::level::B1' in (root / 'csv.csv').read_text()
assert zipfile.is_zipfile(root / 'anki_package.apkg')
window.autosave.stop()
window._force_close = True
window.close()
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
