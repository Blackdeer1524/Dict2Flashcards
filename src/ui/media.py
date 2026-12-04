"""Worker-side media I/O, without widgets or GUI-thread callbacks."""

import os
import shutil
import tempfile
from pathlib import Path

import requests
from PySide6.QtCore import Qt

HEADERS = {"User-Agent": "Mozilla/5.0"}


def fetch_bytes(url, timeout, retries=0):
    for attempt in range(max(0, retries) + 1):
        try:
            response = requests.get(url, headers=HEADERS, timeout=max(0.1, timeout))
            response.raise_for_status()
            return response.content
        except requests.Timeout:
            if attempt >= retries:
                raise


def atomic_audio(source_type, source, destination, timeout=5, cache=None):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".audio-")
    os.close(handle)
    try:
        if cache and Path(cache).is_file():
            shutil.copyfile(cache, temporary)
        elif source_type == "local":
            shutil.copyfile(source, temporary)
        elif source_type == "web":
            Path(temporary).write_bytes(fetch_bytes(source, timeout))
        else:
            raise ValueError(f"Unknown audio source type: {source_type}")
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return str(destination)


def scaled_image(image, width=None, height=None):
    width = max(1, width) if width else image.width()
    height = max(1, height) if height else image.height()
    if image.width() > width or image.height() > height:
        return image.scaled(
            width,
            height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return image


def save_images(images, name_for_source, directory, width=None, height=None):
    """Stage all images, roll back failed commits, and retain shared old files."""
    staged, backups, committed = {}, {}, []
    try:
        for source, image in images:
            destination = Path(directory) / name_for_source(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination in staged:
                raise ValueError(
                    f"Image plugin returned the same filename twice: {destination.name}"
                )
            fd, temporary = tempfile.mkstemp(
                dir=destination.parent, suffix=destination.suffix
            )
            os.close(fd)
            staged[destination] = Path(temporary)
            image = scaled_image(image, width, height)
            if image.isNull() or not image.save(temporary):
                raise OSError(f"Could not save image: {destination}")
        for destination in staged:
            if destination.exists():
                fd, backup = tempfile.mkstemp(
                    dir=destination.parent, prefix=".image-backup-"
                )
                os.close(fd)
                shutil.copyfile(destination, backup)
                backups[destination] = Path(backup)
        for destination, temporary in staged.items():
            os.replace(temporary, destination)
            committed.append(destination)
        return [str(path) for path in staged]
    except Exception:
        for destination in reversed(committed):
            if destination in backups:
                os.replace(backups.pop(destination), destination)
            else:
                destination.unlink(missing_ok=True)
        raise
    finally:
        for path in [*staged.values(), *backups.values()]:
            path.unlink(missing_ok=True)
