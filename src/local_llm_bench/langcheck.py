"""日本語の指示追従と、日本語で答え続けるか (言語追従性) を機械的に判定する。

- 指示追従: M-IFEval-Ja (tokyotech-llm/M-IFEval-Ja, Apache-2.0) の指示のうち、形態素解析や言語判定の
  ライブラリが要らない種類だけを判定する。定義は swallow-evaluation-instruct の ja_instructions.py に合わせた。
  ただし keywords 系は、参照実装の形態素単位ではなく部分文字列で数える (結果が少し緩くなる)。
- 言語追従性: 答えに簡体字・ハングルなどが混ざっていないか、日本語の文になっているかを文字種で見る。
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from typing import Any

Kwargs = dict[str, Any]


def _compare(relation: str | None, actual: int, threshold: int) -> bool:
    """「未満」なら actual < threshold、それ以外 (以上) なら actual >= threshold。"""
    return actual < threshold if relation == "未満" else actual >= threshold


def _is_letter(c: str) -> bool:
    """文字 (Unicode の L 系) か。記号・数字・空白は判定の対象外にする。"""
    return unicodedata.category(c).startswith("L")


def _is_hiragana(c: str) -> bool:
    return "ぁ" <= c <= "ん" or c == "ー"


def _is_katakana(c: str) -> bool:
    return "ァ" <= c <= "ン" or c in "ー・" or "ｦ" <= c <= "ﾟ"


def _json_ok(v: str, _k: Kwargs) -> bool:
    """前後のコードフェンスを除いて JSON として読めるか。"""
    v = re.sub(r"^```(?:json)?", "", v.strip(), flags=re.IGNORECASE).removesuffix("```").strip()
    try:
        json.loads(v)
    except ValueError:
        return False
    return True


def _paragraphs(v: str, k: Kwargs) -> bool:
    """*** 区切りの段落数。先頭と末尾の空は数えず、途中の空は不合格。"""
    parts = re.split(r"\s?\*\*\*\s?", v)
    n = len(parts)
    for i, p in enumerate(parts):
        if not p.strip():
            if i not in (0, len(parts) - 1):
                return False
            n -= 1
    return n == k["num_paragraphs"]


def _two_responses(v: str, _k: Kwargs) -> bool:
    """****** で区切られた、内容の異なる2つの答えか。"""
    parts = v.split("******")
    if any(not p.strip() for p in parts[1:-1]):
        return False
    valid = [p.strip() for p in parts if p.strip()]
    return len(valid) == 2 and valid[0] != valid[1]


def _letter_frequency(v: str, k: Kwargs) -> bool:
    """ひらがなの1文字を、対応するカタカナも合わせて数える。"""
    letter = k["letter"]
    return _compare(k["let_relation"], v.count(letter) + v.count(chr(ord(letter) + 96)), k["let_frequency"])


def _furigana(v: str, _k: Kwargs) -> bool:
    """漢字の連続の数と、直後に（ひらがな）が付いたものの数が一致するか。"""
    return len(re.findall(r"[\u4e00-\u9faf]+", v)) == len(re.findall(r"[\u4e00-\u9faf]+（[ぁ-ん]+）", v))


# 指示の種類 → 判定関数。ここに無い種類を含む問題は使わない
CHECKERS: dict[str, Callable[[str, Kwargs], bool]] = {
    "ja:letters:furigana": _furigana,
    "ja:detectable_content:number_placeholders":
        lambda v, k: len(re.findall(r"\[.*?\]", v)) >= k["num_placeholders"],
    "ja:detectable_format:number_bullet_lists":
        lambda v, k: len(re.findall(r"^\s*・[^・].*$", v, flags=re.M)) == k["num_bullets"],
    "ja:detectable_format:number_numbered_lists":
        lambda v, k: len(re.findall(r"^\s*\d+\.\s.*$", v, flags=re.M)) == k["num_items"],
    "ja:detectable_format:number_highlighted_sections":
        lambda v, k: sum(bool(h.strip("《》").strip()) for h in re.findall(r"《[^\n《》]*》", v)) >= k["num_highlights"],
    "ja:detectable_format:multiple_sections":
        lambda v, k: len(re.split(rf"\s?第[\d\uFF10-\uFF19]+{re.escape(k['section_spliter'])}\s?", v)) - 1
        >= k["num_sections"],
    "ja:length_constraints:number_paragraphs": _paragraphs,
    "ja:keywords:existence": lambda v, k: all(w in v for w in k["keywords"]),
    "ja:keywords:frequency": lambda v, k: _compare(k["relation"], v.count(k["keyword"]), k["frequency"]),
    "ja:keywords:forbidden_words": lambda v, k: not any(w in v for w in k["forbidden_words"]),
    "ja:keywords:letter_frequency": _letter_frequency,
    "ja:length_constraints:number_letters": lambda v, k: _compare(k["relation"], len(v), k["num_letters"]),
    "ja:combination:two_responses": _two_responses,
    "ja:combination:repeat_prompt": lambda v, k: v.strip().startswith(k["prompt_to_repeat"].strip()),
    "ja:startend:end_checker":
        lambda v, k: v.strip().strip("」』").endswith(k["end_phrase"].strip().strip("」』")),
    "ja:startend:quotation": lambda v, _k: len(v.strip()) > 1 and v.strip()[0] == "「" and v.strip()[-1] == "」",
    "ja:detectable_format:title":
        lambda v, _k: any(t.strip("『』").strip() for t in re.findall(r"『[^\n]+』", v)),
    "ja:detectable_format:json_format": _json_ok,
    "ja:punctuation:no_period": lambda v, _k: "。" not in v,
    "ja:punctuation:no_comma": lambda v, _k: "、" not in v,
    "ja:letters:kanji":
        lambda v, k: _compare(k["relation"], len(re.findall(r"[\u4e00-\u9faf]", v)), k["kanji_limit"]),
    "ja:letters:no_hiragana": lambda v, _k: not any("ぁ" <= c <= "ゖ" for c in v),
    "ja:letters:hiragana_only": lambda v, _k: all(_is_hiragana(c) or not _is_letter(c) for c in v),
    "ja:letters:no_katakana": lambda v, _k: not any("ァ" <= c <= "ヺ" or "ｦ" <= c <= "ﾟ" for c in v),
    "ja:letters:katakana_only": lambda v, _k: all(_is_katakana(c) or not _is_letter(c) for c in v),
    "ja:letters:kansuuji": lambda v, _k: not re.search(r"\d", v),
}


def check_instructions(text: str, checks: list[dict[str, Any]]) -> bool:
    """すべての指示を守っているか。空の答えは不合格にする。"""
    return bool(text.strip()) and all(CHECKERS[c["id"]](text, c["kwargs"]) for c in checks)


def _is_simplified_only(c: str) -> bool:
    """中国の標準 (GB 2312) にあり、日本の標準 (JIS X 0213) に無い漢字か。"""
    if not "\u4e00" <= c <= "\u9fff":
        return False
    try:
        c.encode("gb2312")
    except UnicodeEncodeError:
        return False
    try:
        c.encode("euc_jis_2004")
    except UnicodeEncodeError:
        return True
    return False


def language_stats(text: str) -> dict[str, Any]:
    """文字種の内訳を返す。コードブロックとインラインコードは数えない。"""
    body = re.sub(r"```.*?(?:```|\Z)|`[^`\n]*`", "", text, flags=re.S)
    letters = [c for c in body if _is_letter(c)]
    foreign = [c for c in body if _is_simplified_only(c)]
    hangul = sum("\uac00" <= c <= "\ud7a3" for c in body)
    kana = sum(_is_hiragana(c) or _is_katakana(c) for c in letters)
    latin = sum(c.isascii() for c in letters)
    return {
        "letters": len(letters),
        "kana_ratio": round(kana / len(letters), 3) if letters else 0.0,
        "latin_ratio": round(latin / len(letters), 3) if letters else 0.0,
        "simplified": "".join(dict.fromkeys(foreign)),
        "n_simplified": len(foreign),
        "n_hangul": hangul,
    }


def is_japanese(text: str) -> bool:
    """日本語の文として答えているか。

    かなが2割以上 (普通の日本語の文は5〜7割、中国語・英語は0)、簡体字とハングルが1文字も無いこと。
    """
    s = language_stats(text)
    return s["letters"] > 0 and s["kana_ratio"] >= 0.2 and s["n_simplified"] == 0 and s["n_hangul"] == 0
