"""Language normalization and audio-to-subtitle pairing rules."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Final


@dataclass(slots=True, frozen=True)
class LanguageSpec:
    iso639_1: str
    iso639_2b: str
    iso639_2t: str
    display_ru: str
    aliases: tuple[str, ...] = ()
    ru_stems: tuple[str, ...] = ()


@dataclass(slots=True)
class AudioSelection:
    codes: list[str]
    is_bilingual_ru_en: bool
    raw_input: str


LANGUAGE_SPECS: Final[tuple[LanguageSpec, ...]] = (
    LanguageSpec(
        iso639_1="en",
        iso639_2b="eng",
        iso639_2t="eng",
        display_ru="Английский",
        aliases=("en", "eng", "english", "en-us", "en-gb", "en-au", "en-ca"),
        ru_stems=("англ",),
    ),
    LanguageSpec(
        iso639_1="ru",
        iso639_2b="rus",
        iso639_2t="rus",
        display_ru="Русский",
        aliases=("ru", "rus", "russian", "russkiy", "ru-ru"),
        ru_stems=("рус", "росси"),
    ),
    LanguageSpec(
        iso639_1="ja",
        iso639_2b="jpn",
        iso639_2t="jpn",
        display_ru="Японский",
        aliases=("ja", "jpn", "jp", "jap", "japanese", "nihongo", "日本語"),
        ru_stems=("япон",),
    ),
    LanguageSpec(
        iso639_1="ko",
        iso639_2b="kor",
        iso639_2t="kor",
        display_ru="Корейский",
        aliases=("ko", "kor", "kr", "korean", "hangul", "한국어", "조선말"),
        ru_stems=("корей",),
    ),
    LanguageSpec(
        iso639_1="fr",
        iso639_2b="fre",
        iso639_2t="fra",
        display_ru="Французский",
        aliases=("fr", "fre", "fra", "french", "francais", "français", "fr-fr", "fr-ca"),
        ru_stems=("франц",),
    ),
    LanguageSpec(
        iso639_1="de",
        iso639_2b="ger",
        iso639_2t="deu",
        display_ru="Немецкий",
        aliases=("de", "ger", "deu", "german", "deutsch", "de-de", "de-at"),
        ru_stems=("немец", "герман"),
    ),
    LanguageSpec(
        iso639_1="es",
        iso639_2b="spa",
        iso639_2t="spa",
        display_ru="Испанский",
        aliases=("es", "spa", "esp", "spanish", "espanol", "español", "castellano", "es-es", "es-la", "es-mx"),
        ru_stems=("испан",),
    ),
    LanguageSpec(
        iso639_1="it",
        iso639_2b="ita",
        iso639_2t="ita",
        display_ru="Итальянский",
        aliases=("it", "ita", "italian", "italiano", "it-it"),
        ru_stems=("итал",),
    ),
    LanguageSpec(
        iso639_1="pt",
        iso639_2b="por",
        iso639_2t="por",
        display_ru="Португальский",
        aliases=("pt", "por", "pob", "pb", "portuguese", "portugues", "português", "pt-br", "pt-pt", "brazilian"),
        ru_stems=("португ", "бразил"),
    ),
    LanguageSpec(
        iso639_1="zh",
        iso639_2b="chi",
        iso639_2t="zho",
        display_ru="Китайский",
        aliases=("zh", "chi", "zho", "cn", "chs", "cht", "chinese", "mandarin", "cantonese", "zh-cn", "zh-tw", "中文", "汉语", "漢語"),
        ru_stems=("кит",),
    ),
    LanguageSpec(
        iso639_1="uk",
        iso639_2b="ukr",
        iso639_2t="ukr",
        display_ru="Украинский",
        aliases=("uk", "ukr", "ua", "ukrainian", "ukrayinska", "українська", "український"),
        ru_stems=("укр",),
    ),
    LanguageSpec(
        iso639_1="pl",
        iso639_2b="pol",
        iso639_2t="pol",
        display_ru="Польский",
        aliases=("pl", "pol", "polish", "polski"),
        ru_stems=("польск", "польш"),
    ),
    LanguageSpec(
        iso639_1="tr",
        iso639_2b="tur",
        iso639_2t="tur",
        display_ru="Турецкий",
        aliases=("tr", "tur", "turkish", "turkce", "türkçe"),
        ru_stems=("турец", "турц"),
    ),
    LanguageSpec(
        iso639_1="ar",
        iso639_2b="ara",
        iso639_2t="ara",
        display_ru="Арабский",
        aliases=("ar", "ara", "arabic", "العربية"),
        ru_stems=("араб",),
    ),
    LanguageSpec(
        iso639_1="nl",
        iso639_2b="dut",
        iso639_2t="nld",
        display_ru="Нидерландский",
        aliases=("nl", "dut", "nld", "dutch", "nederlands"),
        ru_stems=("нидерланд", "голланд"),
    ),
    LanguageSpec(
        iso639_1="sv",
        iso639_2b="swe",
        iso639_2t="swe",
        display_ru="Шведский",
        aliases=("sv", "swe", "swedish", "svenska"),
        ru_stems=("швед",),
    ),
    LanguageSpec(
        iso639_1="no",
        iso639_2b="nor",
        iso639_2t="nor",
        display_ru="Норвежский",
        aliases=("no", "nor", "nob", "nno", "norwegian", "norsk"),
        ru_stems=("норвеж",),
    ),
    LanguageSpec(
        iso639_1="da",
        iso639_2b="dan",
        iso639_2t="dan",
        display_ru="Датский",
        aliases=("da", "dan", "danish", "dansk"),
        ru_stems=("датск",),
    ),
    LanguageSpec(
        iso639_1="fi",
        iso639_2b="fin",
        iso639_2t="fin",
        display_ru="Финский",
        aliases=("fi", "fin", "finnish", "suomi"),
        ru_stems=("фин",),
    ),
    LanguageSpec(
        iso639_1="cs",
        iso639_2b="cze",
        iso639_2t="ces",
        display_ru="Чешский",
        aliases=("cs", "cze", "ces", "czech", "cestina", "čeština"),
        ru_stems=("чеш",),
    ),
    LanguageSpec(
        iso639_1="hu",
        iso639_2b="hun",
        iso639_2t="hun",
        display_ru="Венгерский",
        aliases=("hu", "hun", "hungarian", "magyar"),
        ru_stems=("венгер",),
    ),
    LanguageSpec(
        iso639_1="ro",
        iso639_2b="rum",
        iso639_2t="ron",
        display_ru="Румынский",
        aliases=("ro", "rum", "ron", "romanian", "romana", "română"),
        ru_stems=("румын",),
    ),
    LanguageSpec(
        iso639_1="el",
        iso639_2b="gre",
        iso639_2t="ell",
        display_ru="Греческий",
        aliases=("el", "gre", "ell", "greek", "ελληνικά"),
        ru_stems=("греч",),
    ),
    LanguageSpec(
        iso639_1="he",
        iso639_2b="heb",
        iso639_2t="heb",
        display_ru="Иврит",
        aliases=("he", "heb", "iw", "hebrew", "עברית"),
        ru_stems=("иврит",),
    ),
    LanguageSpec(
        iso639_1="hi",
        iso639_2b="hin",
        iso639_2t="hin",
        display_ru="Хинди",
        aliases=("hi", "hin", "hindi", "हिन्दी"),
        ru_stems=("хинди",),
    ),
    LanguageSpec(
        iso639_1="th",
        iso639_2b="tha",
        iso639_2t="tha",
        display_ru="Тайский",
        aliases=("th", "tha", "thai", "ไทย"),
        ru_stems=("тайск",),
    ),
    LanguageSpec(
        iso639_1="vi",
        iso639_2b="vie",
        iso639_2t="vie",
        display_ru="Вьетнамский",
        aliases=("vi", "vie", "vietnamese", "tiếng việt"),
        ru_stems=("вьетнам",),
    ),
    LanguageSpec(
        iso639_1="id",
        iso639_2b="ind",
        iso639_2t="ind",
        display_ru="Индонезийский",
        aliases=("id", "ind", "indonesian", "bahasa"),
        ru_stems=("индонез",),
    ),
    LanguageSpec(
        iso639_1="fa",
        iso639_2b="per",
        iso639_2t="fas",
        display_ru="Персидский",
        aliases=("fa", "per", "fas", "persian", "farsi", "فارسی"),
        ru_stems=("персид", "фарси"),
    ),
    LanguageSpec(
        iso639_1="bg",
        iso639_2b="bul",
        iso639_2t="bul",
        display_ru="Болгарский",
        aliases=("bg", "bul", "bulgarian", "български"),
        ru_stems=("болгар",),
    ),
    LanguageSpec(
        iso639_1="sr",
        iso639_2b="srp",
        iso639_2t="srp",
        display_ru="Сербский",
        aliases=("sr", "srp", "serbian", "српски"),
        ru_stems=("серб",),
    ),
    LanguageSpec(
        iso639_1="hr",
        iso639_2b="hrv",
        iso639_2t="hrv",
        display_ru="Хорватский",
        aliases=("hr", "hrv", "croatian", "hrvatski"),
        ru_stems=("хорват",),
    ),
    LanguageSpec(
        iso639_1="sk",
        iso639_2b="slo",
        iso639_2t="slk",
        display_ru="Словацкий",
        aliases=("sk", "slo", "slk", "slovak", "slovenčina"),
        ru_stems=("словац",),
    ),
    LanguageSpec(
        iso639_1="be",
        iso639_2b="bel",
        iso639_2t="bel",
        display_ru="Белорусский",
        aliases=("be", "bel", "belarusian", "беларуская"),
        ru_stems=("белорус", "беларус"),
    ),
    LanguageSpec(
        iso639_1="kk",
        iso639_2b="kaz",
        iso639_2t="kaz",
        display_ru="Казахский",
        aliases=("kk", "kaz", "kazakh", "қазақ"),
        ru_stems=("казах",),
    ),
)

_BY_ISO1: Final[dict[str, LanguageSpec]] = {spec.iso639_1: spec for spec in LANGUAGE_SPECS}
_DISPLAY_EN: Final[dict[str, str]] = {
    "en": "English",
    "ru": "Russian",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "zh": "Chinese",
    "uk": "Ukrainian",
    "pl": "Polish",
    "tr": "Turkish",
    "ar": "Arabic",
    "nl": "Dutch",
    "sv": "Swedish",
    "no": "Norwegian",
    "da": "Danish",
    "fi": "Finnish",
    "cs": "Czech",
    "hu": "Hungarian",
    "ro": "Romanian",
    "el": "Greek",
    "he": "Hebrew",
    "hi": "Hindi",
    "th": "Thai",
    "vi": "Vietnamese",
    "id": "Indonesian",
    "fa": "Persian",
    "bg": "Bulgarian",
    "sr": "Serbian",
    "hr": "Croatian",
    "sk": "Slovak",
    "be": "Belarusian",
    "kk": "Kazakh",
}
_ALIAS_MAP: Final[dict[str, str]] = {}
_STEM_MAP: Final[list[tuple[str, str]]] = []

for _spec in LANGUAGE_SPECS:
    for _alias in _spec.aliases:
        _ALIAS_MAP[_alias.lower()] = _spec.iso639_1
    for _stem in _spec.ru_stems:
        _STEM_MAP.append((_stem, _spec.iso639_1))

# Longer stems matched first to avoid partial ambiguity.
_STEM_MAP.sort(key=lambda item: len(item[0]), reverse=True)

_NOISE_TOKENS: Final[frozenset[str]] = frozenset(
    {
        "дорожка",
        "аудио",
        "аудиодорожка",
        "звук",
        "язык",
        "озвучка",
        "дубляж",
        "оригинал",
        "перевод",
        "track",
        "audio",
        "sound",
        "lang",
        "language",
        "dub",
        "original",
        "sub",
        "subs",
        "subtitle",
        "subtitles",
        "субтитры",
        "и",
        "and",
        "with",
        "с",
        "aac",
        "ac3",
        "eac3",
        "dts",
        "flac",
        "mp3",
        "opus",
        "pcm",
        "truehd",
        "atmos",
        "ch",
        "channels",
        "кан",
        "стерео",
        "stereo",
        "mono",
        "5.1",
        "7.1",
        "2.0",
    }
)

_BILINGUAL_KEYWORDS: Final[tuple[str, ...]] = (
    "bilingual",
    "двуязыч",
    "билингв",
    "dual audio",
    "dualaudio",
)

_TOKEN_SPLIT_RE = re.compile(r"[\s()\[\]{},;/+|\\:._\-–—]+")


def _match_token(token: str) -> str | None:
    cleaned = token.strip().lower().replace("ё", "е")
    if not cleaned or cleaned in _NOISE_TOKENS or cleaned.isdigit():
        return None
    if cleaned in _ALIAS_MAP:
        return _ALIAS_MAP[cleaned]
    if "-" in cleaned or "_" in cleaned:
        prefix = re.split(r"[-_]", cleaned, maxsplit=1)[0]
        if prefix in _ALIAS_MAP:
            return _ALIAS_MAP[prefix]
    for stem, iso1 in _STEM_MAP:
        if cleaned.startswith(stem):
            return iso1
    return None


def normalize_language_code(raw: str) -> str:
    """Normalize an ISO code, language name, or Russian stem to ISO-639-1 (or 'und')."""
    if not raw:
        return "und"
    text = str(raw).strip().lower().replace("ё", "е")
    if not text or text in {"und", "unknown", "unk", "none", "n/a", "неизвестный", "не указан"}:
        return "und"

    direct = _ALIAS_MAP.get(text)
    if direct:
        return direct

    # Check locale form like en_US or pt-BR before splitting on hyphens
    locale_norm = text.replace("_", "-")
    if locale_norm in _ALIAS_MAP:
        return _ALIAS_MAP[locale_norm]

    matched = _match_token(text)
    if matched:
        return matched

    for token in _TOKEN_SPLIT_RE.split(text):
        code = _match_token(token)
        if code:
            return code
    return "und"


def language_display_name(code: str, ui_lang: str = "ru") -> str:
    """Return localized display name for a language code or label."""
    norm = normalize_language_code(code)
    if (ui_lang or "ru").strip().lower() == "en":
        if norm in _DISPLAY_EN:
            return _DISPLAY_EN[norm]
        if norm == "und":
            return "Unknown"
        return norm.upper()
    spec = _BY_ISO1.get(norm)
    if spec is not None:
        return spec.display_ru
    if norm == "und":
        return "Неизвестный"
    return norm.upper()


def to_iso639_2b(code: str) -> str:
    """Convert any supported language code/label to ISO-639-2/B (for OpenSubtitles REST)."""
    norm = normalize_language_code(code)
    spec = _BY_ISO1.get(norm)
    return spec.iso639_2b if spec is not None else "und"


def to_iso639_2t(code: str) -> str:
    """Convert any supported language code/label to ISO-639-2/T (for Stremio/FFmpeg)."""
    norm = normalize_language_code(code)
    spec = _BY_ISO1.get(norm)
    return spec.iso639_2t if spec is not None else "und"


def parse_audio_track_input(raw: str) -> AudioSelection:
    """Parse user-entered audio track text into normalized language codes."""
    raw_str = "" if raw is None else str(raw)
    lowered = raw_str.strip().lower().replace("ё", "е")
    if not lowered:
        return AudioSelection(codes=[], is_bilingual_ru_en=False, raw_input=raw_str)

    for kw in _BILINGUAL_KEYWORDS:
        if kw in lowered:
            return AudioSelection(codes=["ru", "en"], is_bilingual_ru_en=True, raw_input=raw_str)

    codes: list[str] = []
    seen: set[str] = set()

    # Check full cleaned text first only if it has no obvious separator tokens
    for token in _TOKEN_SPLIT_RE.split(lowered):
        code = _match_token(token)
        if code and code not in seen:
            seen.add(code)
            codes.append(code)

    if not codes:
        single = _match_token(lowered)
        if single:
            codes.append(single)
            seen.add(single)

    is_bilingual_ru_en = "ru" in seen and "en" in seen
    if is_bilingual_ru_en and len(codes) == 2:
        codes = ["ru", "en"]

    return AudioSelection(
        codes=codes,
        is_bilingual_ru_en=is_bilingual_ru_en,
        raw_input=raw_str,
    )


def suggest_subtitle_languages(audio_input: str) -> list[str]:
    """Return suggested subtitle ISO-639-1 targets based on audio track language (Russian excluded)."""
    selection = parse_audio_track_input(audio_input)
    result: list[str] = []
    for code in selection.codes:
        if code != "ru" and code not in result:
            result.append(code)
    if "en" not in result:
        result.append("en")
    return result
