"""Folder and file names that work in Linux, SMB, Windows and Music Assistant."""

import re
import unicodedata

RESERVED = {"con", "prn", "aux", "nul", *(f"{n}{i}" for n in ("com", "lpt") for i in range(1, 10))}
MAX_BYTES = 180  # leaves room for the number, a suffix and the extension
VARIOUS = "Various Artists"


def safe_name(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    # Music Assistant skips names with emoji on SMB.
    text = "".join("" if ord(c) > 0xFFFF or unicodedata.category(c) in ("So", "Cs", "Co", "Cf")
                   else "_" if unicodedata.category(c) == "Cc" or c in '<>:"/\\|?*' else c
                   for c in text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^[._\s]+", "", text)  # hidden, or ignored by Music Assistant
    text = text.encode()[:MAX_BYTES].decode(errors="ignore").rstrip(". ")
    if text.split(".")[0].strip().lower() in RESERVED:
        text = text.replace(".", "_") + "_"
    return text or "Sin nombre"


def safe_file(name: str) -> str:
    """The same for a file. What it ends in says what it is, so that is never cut."""
    name = (name or "").rpartition("/")[2]
    stem, dot, suffix = name.rpartition(".")
    if stem and re.fullmatch(r"[A-Za-z0-9]{1,5}", suffix):
        return f"{safe_name(stem)}.{suffix}"
    return safe_name(name)


def same_name(text: str) -> str:
    """Equal for names that a network share may confuse."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFKC", text).casefold())


def similar(text: str) -> str:
    """Equal for titles that a person would call the same."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", (text or "").casefold())
                    if not unicodedata.combining(c))
    plain = re.sub(r"^the\s+", "", plain.strip())
    return re.sub(r"[\W_]+", "", plain) or same_name(text or "").strip()
