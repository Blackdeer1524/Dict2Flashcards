"""Exercise the bundled image plugins with isolated configs and realistic HTML."""

import importlib
import json
from pathlib import Path
import shutil
import sys
from types import ModuleType
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

from src.consts import ParserType
from src.plugins_loading.wrappers import BatchGeneratorWrapper, ExternalDataGenerator


@pytest.fixture
def image_plugin(tmp_path, monkeypatch):
    modules = []

    def load(provider):
        target = tmp_path / provider
        target.mkdir()
        source = (
            Path(__file__).resolve().parents[1]
            / "src/plugins/parsers/image"
            / provider
            / "main.py"
        )
        shutil.copyfile(source, target / "main.py")
        name = f"src.plugins.parsers.image._image_{provider}_test"
        package = ModuleType(name)
        package.__path__ = [str(target)]
        monkeypatch.setitem(sys.modules, name, package)
        modules.append(name)
        module = importlib.import_module(name + ".main")
        if provider == "google":
            # HTTP parser tests must not start a live browser. Browser rendering
            # has separate integration and live acceptance tests.
            module.config["browser_fallback"] = False
        return module

    yield load
    for name in modules:
        sys.modules.pop(name + ".main", None)


def wrapped(plugin):
    return ExternalDataGenerator(
        BatchGeneratorWrapper(
            ParserType.web, plugin.PLUGIN_NAME, plugin.config, plugin.get
        )
    )


def response(html, status=200):
    return Mock(
        text=html,
        content=html.encode(),
        status_code=status,
        url="https://example.test/search",
    )


def drain(generator, size, word="test"):
    urls = []
    while (batch := generator.get(size, word=word)) is not None:
        assert all(not result.error_message for result in batch)
        values = [url for result in batch for url in result.result]
        assert len(values) <= size
        urls.extend(values)
    return urls


def test_google_callback_does_not_depend_on_fixed_array_positions(
    image_plugin, monkeypatch
):
    plugin = image_plugin("google")
    urls = [f"https://images.example.test/{index}.jpg" for index in range(5)]
    payload = {
        "changed": [
            ["https://encrypted-tbn0.gstatic.com/images?q=thumb", 80, 60],
            *[[url, 640, 480] for url in urls],
        ]
    }
    html = (
        "<script>AF_initDataCallback({key:'new', data:"
        + json.dumps(payload)
        + ", sideChannel:{}});</script>"
    )
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert drain(wrapped(plugin), 2) == urls


def test_google_legacy_metadata_skips_bad_records_and_batches(
    image_plugin, monkeypatch
):
    plugin = image_plugin("google")
    urls = [f"https://images.example.test/{index}.jpg" for index in range(3)]
    html = '<div class="rg_meta">broken</div>' + "".join(
        '<div class="rg_meta">' + json.dumps({"ou": url}) + "</div>"
        for url in urls + urls[:1]
    )
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert drain(wrapped(plugin), 2) == urls


def test_getty_uses_published_image_urls_and_full_batches(image_plugin, monkeypatch):
    plugin = image_plugin("gettyimages")
    urls = [
        f"https://media.gettyimages.com/id/{index}/photo/sample.jpg?s=612x612&k=20&c=signature"
        for index in range(5)
    ]
    html = (
        '<div class="new-gallery">'
        + "".join(f'<img src="{url}">' for url in urls[:3])
        + "</div>"
    )
    html += (
        '<script id="__NEXT_DATA__" type="application/json">'
        + json.dumps({"props": {"images": [{"contentUrl": url} for url in urls[3:]]}})
        + "</script>"
    )
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert drain(wrapped(plugin), 2) == urls


@pytest.mark.parametrize("provider", ["google", "gettyimages"])
def test_empty_image_query_does_not_fetch(image_plugin, monkeypatch, provider):
    plugin = image_plugin(provider)
    request = Mock(return_value=response(""))
    monkeypatch.setattr(plugin.requests, "get", request)
    result = wrapped(plugin).get(2, word="  ")[0]
    assert not result.result
    assert result.error_message
    request.assert_not_called()


@pytest.mark.parametrize("provider", ["google", "gettyimages"])
def test_unrecognized_image_page_is_reported(image_plugin, monkeypatch, provider):
    plugin = image_plugin(provider)
    monkeypatch.setattr(
        plugin.requests,
        "get",
        Mock(return_value=response("<html><title>Search</title></html>")),
    )
    result = wrapped(plugin).get(2, word="test")[0]
    assert not result.result
    assert result.error_message


@pytest.mark.parametrize("provider", ["google", "gettyimages"])
@pytest.mark.parametrize("status", [403, 429])
def test_image_provider_http_errors_are_visible(
    image_plugin, monkeypatch, provider, status
):
    plugin = image_plugin(provider)
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response("", status)))
    result = wrapped(plugin).get(2, word="test")[0]
    assert not result.result
    assert f"HTTP {status}" in result.error_message


@pytest.mark.parametrize("provider", ["google", "gettyimages"])
def test_image_verification_pages_are_reported(image_plugin, monkeypatch, provider):
    plugin = image_plugin(provider)
    html = '<html><title>Attention Required! | Cloudflare</title><form id="challenge-form"></form></html>'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    result = wrapped(plugin).get(2, word="test")[0]
    assert not result.result
    assert "verification" in result.error_message


def test_google_javascript_only_response_is_reported(image_plugin, monkeypatch):
    plugin = image_plugin("google")
    html = '<html><a href="/httpservice/retry/enablejs?token=example">Enable JavaScript</a></html>'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    result = wrapped(plugin).get(2, word="test")[0]
    assert not result.result
    assert "JavaScript" in result.error_message


@pytest.mark.parametrize("provider", ["google", "gettyimages"])
def test_image_search_encodes_query_and_honors_timeout(
    image_plugin, monkeypatch, provider
):
    plugin = image_plugin(provider)
    plugin.config["timeout"] = 2.5
    request = Mock(return_value=response(""))
    monkeypatch.setattr(plugin.requests, "get", request)
    wrapped(plugin).get(2, word="  ice cream/?  ")
    assert request.call_args.kwargs["timeout"] == 2.5
    if provider == "google":
        assert request.call_args.kwargs["params"]["q"] == "ice cream/?"
    else:
        assert request.call_args.args[0].endswith("/ice%20cream%2F%3F")


def test_google_result_links_and_thumbnail_fallback(image_plugin, monkeypatch):
    plugin = image_plugin("google")
    html = '<a href="/imgres?imgurl=https%3A%2F%2Fexample.test%2Fimage.jpg%3Fx%3D1%26y%3D2"><img src="https://encrypted-tbn0.gstatic.com/images?q=tbn:sample"></a>'
    request = Mock(return_value=response(html))
    monkeypatch.setattr(plugin.requests, "get", request)
    assert drain(wrapped(plugin), 2) == ["https://example.test/image.jpg?x=1&y=2"]
    request.return_value = response(
        '<img src="https://encrypted-tbn0.gstatic.com/images?q=tbn:sample">'
    )
    assert drain(wrapped(plugin), 2) == [
        "https://encrypted-tbn0.gstatic.com/images?q=tbn:sample"
    ]


@pytest.mark.parametrize("provider", ["google", "gettyimages"])
def test_image_plugin_through_qt_with_mocked_http(
    window, qtbot, image_plugin, monkeypatch, provider
):
    from src.app_utils.image_utils import ImageSearch

    plugin = image_plugin(provider)
    base = (
        "https://media.gettyimages.com"
        if provider == "gettyimages"
        else "https://images.example.test"
    )
    urls = [f"{base}/id/{index}/photo/test.png?signature={index}" for index in range(3)]
    if provider == "google":
        html = (
            "<script>AF_initDataCallback({data:"
            + json.dumps({"images": [[url, 24, 16] for url in urls]})
            + "});</script>"
        )
    else:
        html = "".join(f'<img src="{url}">' for url in urls)
    picture = QImage(24, 16, QImage.Format.Format_RGB32)
    picture.fill("red")
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert picture.save(buffer, "PNG")
    payload = bytes(buffer.data())
    downloads = []

    def fetch(url, **kwargs):
        if url in urls:
            downloads.append(url)
            return Mock(content=payload, status_code=200)
        return response(html)

    monkeypatch.setattr(plugin.requests, "get", fetch)
    window.session.generators["image"] = wrapped(plugin)
    window.config["scrappers"]["image"]["name"] = provider
    window.config["image_search"].update(n_rows=1, n_images_in_row=2)
    dialog = ImageSearch(
        window,
        window.session,
        window.jobs,
        window.media_jobs,
        window.lang,
        "test",
        window.editor.draft(),
    )
    qtbot.addWidget(dialog, before_close_func=lambda widget: widget.accept())

    def wait():
        qtbot.waitUntil(
            lambda: (
                not dialog.pending
                and not window.jobs.busy
                and not window.media_jobs.busy
            )
        )
        assert not dialog.status.text()

    dialog.start()
    wait()
    assert dialog.list.count() == 2
    assert all(not dialog.list.item(i).icon().isNull() for i in range(2))
    dialog.list.item(0).setCheckState(Qt.CheckState.Checked)
    dialog.show_more()
    wait()
    assert dialog.list.count() == 3
    assert downloads == urls
    dialog.list.item(2).setCheckState(Qt.CheckState.Checked)
    saved = []
    dialog.saved.connect(saved.append)
    dialog.saved.connect(window.editor.set_images)
    dialog.close()
    qtbot.waitUntil(lambda: bool(saved))
    wait()
    paths = saved[0]
    assert len(paths) == 2
    assert all(Path(path).is_file() and not QImage(path).isNull() for path in paths)
    assert window.editor.collect()["additional"]["local_images"] == paths
    assert not dialog.isVisible()
    reopened = ImageSearch(
        window,
        window.session,
        window.jobs,
        window.media_jobs,
        window.lang,
        "test",
        window.editor.draft(),
    )
    qtbot.addWidget(reopened, before_close_func=lambda widget: widget.accept())
    assert reopened.list.count() == 2
    assert all(
        reopened.list.item(i).checkState() == Qt.CheckState.Checked for i in range(2)
    )
    reopened.accept()


def test_image_dialog_retries_failed_provider_and_clears_error(
    window, qtbot, image_plugin, monkeypatch
):
    from src.app_utils.image_utils import ImageSearch

    plugin = image_plugin("google")
    picture = QImage(10, 10, QImage.Format.Format_RGB32)
    picture.fill("blue")
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    picture.save(buffer, "PNG")
    payload = bytes(buffer.data())
    searches = []

    def fetch(url, **kwargs):
        if url == "https://example.test/image.png":
            return Mock(content=payload)
        searches.append(url)
        if len(searches) == 1:
            return response("", 403)
        return response(
            '<div class="rg_meta">{"ou":"https://example.test/image.png"}</div>'
        )

    monkeypatch.setattr(plugin.requests, "get", fetch)
    window.session.generators["image"] = wrapped(plugin)
    dialog = ImageSearch(
        window, window.session, window.jobs, window.media_jobs, window.lang, "test", {}
    )
    qtbot.addWidget(dialog, before_close_func=lambda widget: widget.accept())
    dialog.start()
    qtbot.waitUntil(lambda: not dialog.pending)
    assert "HTTP 403" in dialog.status.text()
    assert dialog.more.isEnabled()
    dialog.show_more()
    qtbot.waitUntil(lambda: not dialog.pending)
    assert len(searches) == 2
    assert dialog.list.count() == 1
    assert not dialog.status.text()
    dialog.accept()


def test_google_does_not_return_its_own_branding_as_search_images(
    image_plugin, monkeypatch
):
    plugin = image_plugin("google")
    html = '<img src="https://www.gstatic.com/images/branding/googleg_gradient/svg/googleg_gradient_standard_48px.svg">'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    result = wrapped(plugin).get(2, word="ellipse")[0]
    assert not result.result
    assert result.error_message


def test_google_uses_browser_results_with_existing_batch_protocol(
    image_plugin, monkeypatch
):
    from types import ModuleType

    plugin = image_plugin("google")
    plugin.config["browser_fallback"] = True
    html = '<a href="/httpservice/retry/enablejs">Enable JavaScript</a>'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    browser = ModuleType(plugin.__package__ + ".browser")
    browser.rendered_images = Mock(
        return_value=(
            ["https://example.test/one.png", "https://example.test/two.png"],
            "",
        )
    )
    monkeypatch.setitem(sys.modules, browser.__name__, browser)
    assert drain(wrapped(plugin), 1, word="ellipse") == [
        "https://example.test/one.png",
        "https://example.test/two.png",
    ]
    browser.rendered_images.assert_called_once_with(
        "ellipse", plugin.config["browser_timeout"]
    )


def test_google_rate_limit_does_not_launch_browser(image_plugin, monkeypatch):
    plugin = image_plugin("google")
    plugin.config["browser_fallback"] = True
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response("", 429)))
    result = wrapped(plugin).get(1, word="ellipse")[0]
    assert not result.result
    assert "HTTP 429" in result.error_message


def test_google_prefers_rendered_originals_over_http_previews(
    image_plugin, monkeypatch
):
    from types import ModuleType

    plugin = image_plugin("google")
    plugin.config["browser_fallback"] = True
    html = '<img src="https://encrypted-tbn0.gstatic.com/images?q=tbn:small">'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    browser = ModuleType(plugin.__package__ + ".browser")
    browser.rendered_images = Mock(
        return_value=(["https://example.test/original.png"], "")
    )
    monkeypatch.setitem(sys.modules, browser.__name__, browser)
    assert drain(wrapped(plugin), 1) == ["https://example.test/original.png"]
    browser.rendered_images.assert_called_once()


def test_google_parses_recorded_successful_search_response(image_plugin, monkeypatch):
    plugin = image_plugin("google")
    fixtures = Path(__file__).parent / "fixtures"
    html = (fixtures / "google_images_results.html").read_text()
    expected = json.loads((fixtures / "google_images_urls.json").read_text())
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert drain(wrapped(plugin), 2, word="ellipse") == expected


def test_google_reads_embedded_metadata_from_recorded_results(
    image_plugin, monkeypatch
):
    plugin = image_plugin("google")
    fixtures = Path(__file__).parent / "fixtures"
    html = (fixtures / "google_images_escaped.html").read_text()
    expected = json.loads((fixtures / "google_images_escaped_urls.json").read_text())
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert drain(wrapped(plugin), 2, word="test") == expected


@pytest.mark.parametrize("escape_depth", [1, 2])
def test_google_reads_escaped_image_tuples(image_plugin, monkeypatch, escape_depth):
    plugin = image_plugin("google")
    url = "https://example.test/image.jpg?size=large&width=1000"
    metadata = json.dumps([url, 1000, 800])
    for _ in range(escape_depth):
        metadata = json.dumps(metadata)
    html = f"<script>window.metadata = {metadata};</script>"
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert drain(wrapped(plugin), 2, word="test") == [url]
