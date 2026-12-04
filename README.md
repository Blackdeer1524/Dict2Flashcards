# Dict2Flashcards
Sentence-mining app written in Python using PySide6 (Qt 6 Widgets), managed with uv.

# Structure
* [Demonstration](#demonstration)
* [Installation](#installation)
* [Launch](#launch)
* [Hotkeys](#hotkeys)
* [Resulting file](#resulting-file)
* [Plugins](#plugins)
* [Query language documentation](#query-language-documentation)

# [Demonstration](#structure)
![](./app_demonstration/start_to_finish_demo.gif)

### [Drag & Drop](#download-images-from-web) 
#### [Image from browser](#drag--drop) 
![](./app_demonstration/drag_image_from_browser.gif)
#### [Local image](#drag--drop) 
![](./app_demonstration/drag_local_image.gif)
#### [Image link from any text field](#drag--drop) 
![](./app_demonstration/drag_image_link.gif)

### [Paste from clipboard](#download-images-from-web) 
Hotkey: **Ctrl + V**
![](./app_demonstration/paste_image_from_clipboard.gif)

## [Bury card to watch them later](#demonstration)
![](./app_demonstration/bury_and_reopen.gif)

## [Query language](#demonstration)
![](./app_demonstration/add_with_query_lang.gif)

![](./app_demonstration/search_in_deck_with_query_lang.gif)

[Query language docs](#query-language-documentation)

# [Installation](#structure)

## [Downloaded media storage](#installation)

If you use Anki, then choose `<Anki profile name>/collection.media`. Keep in mind that media files aren't shared across profiles. So if you want to create cards for another profile, make sure that you also change `media storage` in `File > Change downloaded media storage`.

## Windows and Linux

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11 or newer.
2. Open a terminal in the project directory and run `uv sync --locked`.
3. Launch with `uv run main.pyw`.

Qt provides widgets, clipboard images, drag and drop, and audio playback. No
Tkinter, GTK, or PyGObject installation is required. Linux still needs the system
libraries required by Qt's display platform and multimedia backend. Global
shortcuts use `pynput` on Windows and Linux/X11; native Wayland capture is limited.
If capture cannot start, the app reports it in the status bar and remains usable.

The compact main window keeps card fields, sentence selection, and audio in one
column, with image search one click away. The saved-card browser uses the same editor. Closing image selection applies the
selected images; failed saves leave the dialog open and retain previous files.

# [Launch](#structure)

```sh
uv run main.pyw
```

Dependencies are defined in `pyproject.toml` and pinned in `uv.lock`. `uv sync`
includes development tools; use `uv sync --locked --no-dev` for a runtime-only
installation. The files under `installation/*/requirements.txt` are generated
compatibility exports, not the source of dependency versions.

To run regression tests without a display:

```sh
QT_QPA_PLATFORM=offscreen uv run pytest
```

Format all Python files with `uv run ruff format .`, or check formatting with
`uv run ruff format --check --output-format concise .`.

On Windows, set `QT_QPA_PLATFORM=offscreen` in the environment before running
`uv run pytest`. The query-language checks can also run with
`uv run python -m src.app_utils.query_language.test_query_lang`.

# [Hotkeys](#structure)
## [Local](#hotkeys)
* Ctrl + 0: Moves app to upper left corner of the screen
* Ctrl + 1..9: picks corresponding sentence
* Ctrl + b: browse added cards
* Ctrl + d: skips current card
* Ctrl + z: returns to a previous card
* Ctrl + q: moves current card to a separate file
* Ctrl + Shift + a: calls \<add word> window
* Ctrl + e: calls \<statistics> window
* Ctrl + f: calls \<find> window

## [Global](#hotkeys)
* Ctrl + c + Space: adds currently highlighted word to deck

![](./app_demonstration/add_word_global_hotkey.gif)

* Ctrl + c + Alt: adds currently highlighted text to the first sentence field

![](./app_demonstration/add_highlighted_sentence_global_hotkey.gif)

# [Resulting file](#structure)
By default, resulting file is an Anki package that is located at the saving directory that you chose.

Card fields:
 1. Sentence example
 2. Word
 3. Definition
 4. Image
 5. Word audio 
 
[How to create custom format processor](#format-processors)

Cards can have other fields, although they will not be displayed.
But they could be used inside
[format](#format-processors) and [card](#card-processors) processors.

# [Plugins](#structure)
All plugins can use 
* all contents of ./src/plugins_management/parsers_return_types
* all contents of ./src/plugins_management/config_management
* all contents of ./src/consts
* cards, decks, preprocessing, query_language, storages, string_utils from ./src/app_utils

Just add 
`from .. import app_utils, parsers_return_types, config_management, consts`
At the header of your file 

To view every plugin interface, see **./src/plugins_loading/interfaces.py**
* [Plugin return types](#plugins-return-types)
* [Parsers](#parsers)
    * [Word parsers](#word-parsers)
        * web
        * Local
    * [Sentence parsers](#sentence-parsers)
    * [Image parsers](#image-parsers)
    * [Audio getters](#audio-getters)
        * web
        * Local
* [Saving](#saving)
    * [Card processors](#card-processors)
    * [Format processors](#format-processors)
* [Themes](#themes)
* [Language packages](#language-packages) 
 
## [Plugins return types](#structure)
All types are located in **./src/plugin_management/parsers_return_types.py**.
They are already available for plugins to use. 

---
### [ImageGenerator](#plugins-return-types)
 * `Generator[tuple[list[str], str], int, tuple[list[str], str]]` 
 * Generator that yields and returns `list of image URLs` and `accompanied error message`. Accepts `required number of URLS` 
---
### [SentenceGenerator](#plugins-return-types) 
 * `Generator[tuple[list[str], str], int, tuple[list[str], str]]`
 * Generator that yields and returns `list of sentences` and `accompanied error message`. Accepts `required number of sentences` 
---
### [AudioGenerator](#plugins-return-types)  
 * `Generator[AudioData, int, AudioData]`
 * Generator that yields and returns `AudioData` and `accompanied error message`. Accepts `required number of audio URLs` 
#### [AudioData](#AudioGenerator)
 * `tuple[list[tuple[str, str]], str]`
 * list of `(audio_url, additional_info)` accompanied with `error message`
---
### [CardFormat](#plugins-return-types)

A Card is essentially a Python dictionary with the following keys:
```python
TagsScheme = dict[str, Unioun[str, list[str], "TagsScheme"]]

class CardFormat(TypedDict):
    word:        str
    special:     NotRequired[list[str]]
    definition:  NotRequired[str]
    examples:    NotRequired[list[str]]
    image_links: NotRequired[list[str]]
    audio_links: NotRequired[list[str]]
    tags:        NotRequired[TagsScheme]
```

![](./app_demonstration/card_fields_usage.png)


Every plugin has to have **config** variable of **LoadableConfig** class 
```
LoadableConfig(config_location: str,
               validation_scheme: dict[Any, tuple[Any, Sequence[Type], Sequence[Any]]],
               docs: str)
```
* `config_location` remains `os.path.dirname(__file__)`. `LoadableConfig` stores
  plugin settings under `configurations/plugins/`, mirroring the path under
  `src/plugins/`. For example:
  * `src/plugins/parsers/audio/web/forvo/` → `configurations/plugins/parsers/audio/web/forvo/config.json`
  * `src/plugins/parsers/word/web/cambridge/` → `configurations/plugins/parsers/word/web/cambridge/config.json`
  * `src/plugins/saving/format_processors/anki_package/` → `configurations/plugins/saving/format_processors/anki_package/config.json`

Existing plugin-local settings are moved automatically on load. If both versions
exist, the centralized settings are used; differing old settings are preserved
as `config.legacy.json` (or a numbered variant) in the same configuration folder.
Application and chain configuration paths stay as configured.

* validation_scheme:
```
{
   <field>: (<default_value>, [supported_type, ...], [valid_value, ...])
   ...
}
```
suppotred_types and valid values can be empty. **In that case, all types/values are valid**
* docs: config documentation

## [Parsers](#plugins)
### [Word parsers](#parsers) 
#### [web](#word-parsers)  
To create a web parser, create a python file inside **./src/plugins/parsers/word/web/** with the following protocol:
  * `config: LoadableConfig`
    * plugin config
  * `SCHEME_DOCS: str`
    * documentation to the resulting scheme
  * `define(query: str) -> tuple[list[CardFormat], str]` 
    * function that defines given word. Returns list of [CardFormat](#cardformat) accompanied with error message

#### [Local](#word-parsers)
Parses local JSON dictionary, that is located in **./media** folder

To register a local dictionary, create a python file inside **./src/plugins/parsers/word/local/** with the following protocol:
  * `config: LoadableConfig`
    * plugin config
  * `DICTIONARY_NAME: str`
    * Relative path to the JSON dictionary of any format. Dictionary is located inside **./media** folder
  * `SCHEME_DOCS: str`
    * documentation to the translated scheme
  * `define(query: str, dictionary: DICTIONARY_T) -> tuple[list[CardFormat], str]`
    * function that returns list of [CardFormat](#cardformat) accompanied with error message in response to a given query

### [Sentence parsers](#parsers)
Select `[web] llm_prompt` and click **Add sentences** to prepare a prompt for an
LLM using the current sentence-search word and the card's edited definition.
The prompt appears as one sentence that you can copy into your preferred LLM;
this plugin runs locally and makes no LLM requests. Set `sentence_count` in its
configuration to change how many example sentences the prompt asks for (default: 5).

To create a sentence parser, create a python file inside **./src/plugins/parsers/sentence/** with the following protocol:
  * `config: LoadableConfig`
    * plugin config
  * `get(word: str, card_data: dict) -> SentenceGenerator`
    [SentenceGenerator](#SentenceGenerator)

### [Image parsers](#parsers)
To create an image parser, create a python file inside **./src/plugins/parsers/image/** with the following protocol:
  * `config: LoadableConfig`
    * plugin config
  * `get(word: str) -> ImageGenerator` 
    * [ImageGenerator](#ImageGenerator)
 
Google Images first tries its HTTP search page, then uses the bundled Qt
WebEngine browser in the background when Google requires JavaScript. A window
appears only if Google requests verification, consent, or sign-in; complete that
step in the window, and the search resumes in the background. Its separate profile is stored under
`configurations/browser_profiles/google_images` so the session can be reused.
The plugin settings `browser_fallback` (default `true`) and `browser_timeout`
(default `120` seconds) control this behavior; `timeout` remains the HTTP timeout.
Google rate limits are reported without launching another request in a browser.

To verify Google search against the real service, including downloading and
saving an image returned for the query:

```sh
uv run pytest -s tests/test_google_browser.py --run-google-live --google-query ellipse
```

This test fails if Google supplies no results or none of its returned images can
be downloaded. It may open a verification window. The separate
`--run-browser` option checks JavaScript rendering with a local test page.

### [Audio getters](#parsers)
#### [web](#audio-getters)
To register web audio getter, create a python file inside **./src/plugins/parsers/audio/web/** with the following protocol:
  * `config: LoadableConfig`
    * plugin config
  * `get(word: str, card_data: dict) -> AudioGenerator` 
    * [AudioGenerator](#AudioGenerator)

Forvo first requests the pronunciation page over HTTP. If it receives a browser
verification page or needs JavaScript, it uses the bundled Qt browser in the
background and returns recordings to the audio panel once they are ready. A
window appears only when verification or sign-in needs your input, then hides
when that step clears. Its separate session is stored
under `configurations/browser_profiles/forvo`. The plugin settings
`browser_fallback` (default `true`) and `browser_timeout` (default `120` seconds)
control the fallback; `timeout` remains the HTTP timeout. Missing word pages
(HTTP 404) and rate limits (HTTP 429) are reported without opening the browser.

To verify real Forvo search, audio panel pagination and selection, downloading,
saving, and decoding a returned recording:

```sh
uv run pytest -s tests/test_forvo_browser.py --run-forvo-live --forvo-query test --forvo-language en
```

This test uses the real provider and may open a verification window. The separate
`--run-browser` option checks the browser flow with a local pronunciation page.

#### [Local](#audio-getters)
To register folder with audio files, create a python file inside **./src/plugins/parsers/audio/local/** with the following protocol:
  * `config: LoadableConfig`
    * plugin config
  * `AUDIO_FOLDER: str`
    * relative path to the folder with audio files that is located inside `./media/audio` folder
  * `get(word: str, card_data: dict) -> AudioGenerator` 
    * [AudioGenerator](#AudioGenerator) but instead of `audio urls` it returns `paths to local audio`. 

## [Saving](#plugins)
### [Card processors](#saving)
You may want to create special card processors to other applications from Anki. These apps may have special requirements for card format. For
Example, to add an audio file to anki, one has to wrap its file name in \[sound:\<filename>].
To create a card processor, create a python file inside **./src/plugins/saving/card_processors/** with the following protocol:
  * `get_save_image_name(word: str, image_source: str, image_parser_name: str, card_data: dict) -> str`
    * returns saving image file name
  * `get_card_image_name(saved_image_path: str) -> str`
    * returns wrapped saved_image_path (this path is *absolute*)
  * `get_save_audio_name(word: str, audio_provider: str, multiple_postfix: str, card_data: dict) -> str`
    * returns saving audio file name
  * `get_card_audio_name(saved_audio_path: str) -> str`
    * returns wrapped saved_audio_path (this path is *absolute*)
  * `process_card(card: dict) -> None`
    * processes card in-place

### [Format processors](#saving)
Transforms saved card collection to needed file format
To create a format processor, create a python file inside **./src/plugins/saving/format_processors/** with the following protocol:
  * `save(deck: SavedDataDeck,
         saving_card_status: CardStatus,
         saving_path: str,
         image_names_wrapper: Callable[[str], str],
         audio_names_wrapper: Callable[[str], str]) -> None`
      * iterates through SavedDataDeck (located in **./src/app_utils/cards.py**) and pickes cards with saving_card_status from which the format is formed. image_names_wrapper and audio_names_wrapper are wrappers from current card processor

## [Themes](#plugins)
To create a theme, create a python file inside **./src/plugins/themes/** with the following protocol:

Theme plugins retain the same dictionary attributes:

| Attribute | Qt role |
| --- | --- |
| `label_cfg` | Labels |
| `button_cfg` | Push buttons |
| `text_cfg` | Text editors and selection colors |
| `entry_cfg` | Single-line editors |
| `checkbutton_cfg` | Checkboxes |
| `toplevel_cfg` | Dialogs |
| `root_cfg` | Application palette |
| `frame_cfg` | Groups |
| `option_menu_cfg` | Parser selectors |
| `option_submenus_cfg` | Menus |

The adapter accepts the existing `bg`/`background`, `fg`/`foreground`,
`selectbackground`, `selectforeground`, tuple/list fonts, and common `relief`
values. Toolkit-specific options without a Qt equivalent are ignored. Themes
must not import the old GUI toolkit to construct their dictionaries.

## [Language packages](#plugins)
To create a language package, create a python file inside **./src/plugins/language_packages/** with the protocol listed inside 
  **./src/plugins_loading/interfaces.LanguagePackageInterface** class
 
# [Query language documentation](#structure)

Queries compile through `Tokenizer` → `Parser` → immutable expression nodes.
`get_card_filter(expression)` remains the application entry point and returns a
callable that evaluates a card. Syntax errors include a column and source marker.
Comparison operators also work without surrounding spaces, and numeric literals
and `d_$` keys support fractional values. Quoted tokens denote field names (or
regex patterns on the left of `in`), as before.

Precedence, from highest to lowest: field paths, method calls and regex `in`;
`not`; comparisons; `and`; `or`. Use parentheses to override it. Vector operations
retain the original Cartesian-product behavior, including when a method supplies
an iterator.

```
Field queries:
    field_1[subfield_1][subfield_2]...[subfield_n]
    returns None if filed(subfield) wasn't found

Logic operators:
    if one of the arguments is None then it is automatically converted to False

    Unary operators:
    * logic operators:
        not

    Binary operators:
    * logic operators
        and, or
    * arithmetics operators:
        <, <=, >, >=, ==, !=

Keywords:
    in
        Checks whether <thing> is in <field>[<subfield_1>][...][<subfield_n>]
        returns False if argument is None

        Example:
            {
                "field": [val_1, .., val_n]}
            }

        thing in field
        Returns True if thing is in [val_1, .., val_n]


Special queries & commands
    $ANY
        Gets result from the whole hierarchy level

        Example:
            {
                "pos": {
                    "noun": {
                        "data": value_1
                    },
                    "verb" : {
                        "data": value_2
                    }
                }
            }

        $ANY returns ["noun", "verb"]
        pos[$ANY][data] returns [value_1, value_2]
        $ANY[$ANY][data] will also returns [value_1, value_2]

    $SELF
        Gets current hierarchy level keys

        Example:
            {
                "field_1": 1,
                "field_2": 2,
            }
        
        $SELF returns ["field_1", "field_2"]

    d_$
        Will convert string expression to a digit.

        By default, every key inside query strings
        (for example, in field[subfield] the keys are field and subfield)
        are treated as strings. If you have an integer/float key or an array
        with specific index, then you would need to use this prefix

        Example:
            {
                "array_field": [1, 2, 3],
                "int_field": {
                    1: [4, 5, 6]
                }
            }

        array_field[d_$1] returns 2
        int_field[d_$1] returns [4, 5, 6]

    f_$
        Will convert a numeric expression to a field

        By default, every stranded decimal-like strings
        are treated as decimals. So if your scheme contains decimal as a
        key you would need this prefix

        Example:
            {
                1: [1, 2, 3],
                2: {
                    "data": [4, 5, 6]
                }
            }

        f_$d_$1 returns [1, 2, 3]
        You would need to also use d_$ prefix, because as 1 would be converted to
        a <field> type, it would also be treated as a string
        Note:
            to get [4, 5, 6] from this scheme you would only need d_$ prefix:
            d_$2[data]

Methods:
    len
        Measures length of iterable object
        returns 0 if argument is None

        Example:
            {
                "field": [1, 2, 3]
            }

        len(field) returns 3

        Example:
            {
                "field": {
                    "subfield_1": {
                        "data": [1, 2, 3]
                    },
                    "subfield_2": {
                        "data": [4, 5]
                    }
                }
            }

        len(field[$ANY][data]) = len([[1, 2, 3], [4, 5]]) = 2

    split
        Splits given string or list of strings
        returns empty list if argument is None

        Example:
            {
                "field": "text with spaces",
                "list_field": ["text with spaces 1", "text with spaces 2"]
            }

        split(field) = ["text", "with", "spaces"]
        split(list_field) = [["text", "with", "spaces", "1"],
                             ["text", "with", "spaces", "2"]]

    any
        Returns True if one of items is True
        returns False if argument is None

        Example:
            {
                "field": {
                    "subfield_1": {
                        "data": 1
                    },
                    "subfield_2": {
                        "data": 2
                    }
                }
            }

       any(field[$ANY][data] > 1) returns True

    all
        Returns True if all items are True
        returns False if argument is None

        Example:
            {
                "field": {
                    "subfield_1": {
                        "data": 1
                    },
                    "subfield_2": {
                        "data": 2
                    }
                }
            }

        all($ANY[$ANY][data] > 0) returns True
        all($ANY[$ANY][data] > 1) returns False

    lower
        Makes all strings lowercase
        returns empty string ("") if argument is None

        Example:
            {
                "field_1": ["ABC", "abc", "AbC"],
                "field_2": "ABC"
            }
        
        lower(field_1) returns ["abc", "abc", "abc"]
        lower(field_2) returns "abc"

    upper
        Makes all strings uppercase
        returns empty string ("") if argument is None

        Example:
            {
                "field_1": ["ABC", "abc", "AbC"],
                "field_2": "abc"
            }
        
        upper(field_1) returns ["ABC", "ABC", "ABC", ""]
        upper(field_2) returns "ABC"

    reduce
        Flattens one layer of nested list result:
        returns empty list if argument is None

        Example:
            {
                "field_1": ["a", "b", "c"],
                "field_2": ["d", "e", "f"]
            }
        $ANY returns [["a", "b", "c"], ["d", "e", "f"]]
        reduce($ANY) returns ["a", "b", "c", "d", "e", "f"]
        Note:
            {
                "field_1": [["a"], ["b"], ["c"]],
                "field_2": [[["d"], ["e"], ["f"]]]
            }
        $ANY returns [[["a"], ["b"], ["c"]], [[["d"], ["e"], ["f"]]]]
        reduce($ANY) returns [["a"], ["b"], ["c"], [["d"], ["e"], ["f"]]]

    Note:
        You can also combine methods:
        Example:
            {
                "field_1": ["ABC", "abc", "AbC"],
                "field_2": ["Def", "dEF", "def"]
            }
        lower(reduce($ANY)) returns ["abc", "abc", "abc", "def", "def", "def"]

Evaluation precedence:
1) expressions in parentheses
2) keywords, methods
3) unary operators
4) binary operators
```
