"""Application state and plugin orchestration, independent of Qt widgets."""

import copy
import json
import os
from datetime import datetime
from pathlib import Path

from .app_utils.cards import Card
from .app_utils.decks import CardStatus, Deck, SavedDataDeck
from .app_utils.storages import FrozenDict
from .consts import CardFields, ParserType, TypedParserName
from .consts.paths import HISTORY_FILE_PATH
from .plugins_loading.wrappers import ExternalDataGenerator


CHAIN_KEYS = {
    "word": "word_parsers",
    "sentence": "sentence_parsers",
    "image": "image_parsers",
    "audio": "audio_getters",
}


class Session:
    def __init__(self, config, plugins, chains):
        self.config, self.plugins, self.chains = config, plugins, chains
        self.history = {}
        if HISTORY_FILE_PATH.exists():
            self.history = json.loads(HISTORY_FILE_PATH.read_text(encoding="utf-8"))
        self.saved = SavedDataDeck()
        self.generators = {}
        self.reset_generators()
        self.open_deck(config["directories"]["last_open_file"])

    def parser_names(self, kind):
        collections = {
            "word": [
                (ParserType.web, self.plugins.web_word_parsers),
                (ParserType.local, self.plugins.local_word_parsers),
            ],
            "sentence": [(ParserType.web, self.plugins.web_sent_parsers)],
            "image": [(ParserType.web, self.plugins.web_image_parsers)],
            "audio": [
                (ParserType.web, self.plugins.web_audio_getters),
                (ParserType.local, self.plugins.local_audio_getters),
            ],
        }
        names = [
            TypedParserName(t, name).full_name
            for t, collection in collections[kind]
            for name in collection.loaded
        ]
        names += [
            TypedParserName(ParserType.chain, name).full_name
            for name in self.chains[CHAIN_KEYS[kind]]
        ]
        return (["default"] if kind == "audio" else []) + names

    def reset_generators(self):
        for kind in CHAIN_KEYS:
            item = self.config["scrappers"][kind]
            full_name = (
                "default"
                if kind == "audio" and (not item["name"] or item["type"] == "default")
                else TypedParserName(ParserType(item["type"]), item["name"]).full_name
            )
            names = self.parser_names(kind)
            if not names:
                raise ValueError(f"No usable {kind} plugins are installed")
            self.select_parser(kind, full_name if full_name in names else names[0])

    def select_parser(self, kind, name):
        if kind == "audio" and name == "default":
            self.generators[kind] = None
            self.config["scrappers"][kind].update(type="default", name="")
            return
        info = TypedParserName.split_full_name(name)
        getter = getattr(
            self.plugins,
            {
                "word": "get_card_generator",
                "sentence": "get_sentence_parser",
                "image": "get_image_parser",
                "audio": "get_audio_getter",
            }[kind],
        )
        generator = getter(parser_info=info, chain_data=self.chains[CHAIN_KEYS[kind]])
        self.generators[kind] = (
            generator if kind == "word" else ExternalDataGenerator(generator)
        )
        self.config["scrappers"][kind].update(type=str(info.parser_t), name=info.name)
        if kind == "word" and hasattr(self, "deck"):
            self.deck.update_card_generator(generator)

    def open_deck(self, path):
        # Construct and validate first so a malformed file cannot replace the
        # active session or its unsaved export data.
        deck = Deck(str(path), self.history.get(str(path), -1), self.generators["word"])
        source, card = deck.get_card()
        data = card.to_dict()
        self.processor.process_card(data)
        self.deck = deck
        self.config["directories"]["last_open_file"] = str(path)
        self.saved = SavedDataDeck()
        self.stamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")
        self.first_index = max(0, self.deck.get_pointer_position())
        self.current_source, self.current = source, data

    @property
    def processor(self):
        return self.plugins.get_card_processor(self.config["deck"]["card_processor"])

    def next_card(self):
        source, card = self.deck.get_card()
        data = card.to_dict()
        self.processor.process_card(data)
        return source, data

    def navigate(self, offset):
        current = self.deck.get_pointer_position()
        target = min(len(self.deck), max(self.first_index, current + offset))
        delta = target - current
        self.saved.move(delta)
        self.deck.move(delta - 1)
        self.current_source, self.current = self.next_card()

    def commit(self, status, data):
        if self.deck.get_pointer_position() >= len(self.deck):
            self.deck.insert_cards([(ParserType.custom.prefix(), Card(data))])
            self.deck.get_card()
        self.saved.append(status, copy.deepcopy(data))
        self.current_source, self.current = self.next_card()

    def insert_results(self, results):
        pairs = []
        for result in results:
            info = result.parser_info
            name = info.full_name
            if self.generators["word"].parser_info.parser_t == ParserType.chain:
                name = TypedParserName(
                    info.parser_t,
                    self.generators["word"].parser_info.full_name + info.name,
                ).full_name
            pairs.extend((name, card) for card in result.result)
        if not pairs:
            return False
        self.deck.insert_cards(pairs)
        self.current_source, self.current = self.next_card()
        return True

    def fetch(self, kind, generator, word, data, batch):
        arguments = {"word": word}
        if kind != "image":
            arguments["card_data"] = copy.deepcopy(data)
        return generator.get(batch_size=batch, **arguments) or []

    def audio_record(self, word, data, info, source):
        name = self.processor.get_save_audio_name(
            word, info.full_name, str(abs(hash(source)))[:8], data
        )
        return (
            str(info.parser_t),
            source,
            os.path.join(self.config["directories"]["media_dir"], name),
        )

    def choose_audio(self, data, explicit, groups):
        """Return (source type, source, destination) tuples for the configured policy."""
        if explicit:
            return explicit
        mode = self.config["app"]["audio_autochoose_mode"]
        if mode == "off":
            return []
        dictionary = [
            record for default, records in groups if default for record in records
        ]
        if mode == "first_default_audio":
            return dictionary[:1]
        if mode == "all_default_audios":
            return dictionary
        available = [records for _, records in groups if records]
        if mode == "first_available_audio":
            return available[0][:1] if available else []
        if mode == "first_available_audio_source":
            return available[0] if available else []
        return [record for records in available for record in records]

    def replace_saved(self, index, data):
        card = copy.deepcopy(data)
        additional = card.pop(SavedDataDeck.ADDITIONAL_DATA, {})
        self.saved._data[index] = FrozenDict(
            {
                SavedDataDeck.CARD_STATUS: CardStatus.ADD,
                SavedDataDeck.CARD_DATA: Card(card),
                SavedDataDeck.ADDITIONAL_DATA: additional,
            }
        )

    def save(self):
        self.history[self.config["directories"]["last_open_file"]] = (
            self.deck.get_pointer_position() - 1
        )
        self.config.save()
        self.chains.save()
        HISTORY_FILE_PATH.write_text(
            json.dumps(self.history, indent=4), encoding="utf-8"
        )
        self.deck.save()
        deck_name = Path(self.config["directories"]["last_open_file"]).stem
        base = str(
            Path(self.config["directories"]["last_save_dir"])
            / f"{deck_name} {self.stamp}"
        )
        for name, status, suffix in [
            (self.config["deck"]["saving_format"], CardStatus.ADD, ""),
            ("json_deck_audio", CardStatus.ADD, " audios"),
            ("json_deck_cards", CardStatus.BURY, " buried"),
        ]:
            self.plugins.get_deck_saving_formats(name).save(
                self.saved,
                status,
                base + suffix,
                self.processor.get_card_image_name,
                self.processor.get_card_audio_name,
            )
