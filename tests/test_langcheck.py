"""日本語の指示追従・言語追従性の判定のテスト。"""

import pytest

from local_llm_bench.langcheck import CHECKERS, check_instructions, is_japanese, language_stats
from local_llm_bench.quality import grade


@pytest.mark.parametrize(("kind", "kwargs", "good", "bad"), [
    ("ja:punctuation:no_comma", {}, "今日は晴れです。", "今日は、晴れです。"),
    ("ja:letters:hiragana_only", {}, "みずは たいせつ！", "水はたいせつ"),
    ("ja:letters:katakana_only", {}, "ドリアン・ハ アマイ。", "ドリアンは甘い"),
    ("ja:letters:kansuuji", {}, "一一九二年", "1192年"),
    ("ja:letters:furigana", {}, "地球（ちきゅう）は", "地球は"),
    ("ja:detectable_format:number_bullet_lists", {"num_bullets": 2}, "・一\n・二", "・一\n・二\n・三"),
    ("ja:length_constraints:number_paragraphs", {"num_paragraphs": 2}, "一\n***\n二", "一\n\n二"),
    ("ja:keywords:frequency", {"relation": "以上", "keyword": "アプリ", "frequency": 2}, "アプリとアプリ", "アプリ"),
    ("ja:keywords:letter_frequency", {"let_relation": "未満", "letter": "し", "let_frequency": 2}, "しか", "しシ"),
    ("ja:startend:end_checker", {"end_phrase": "以上です。"}, "説明。以上です。", "以上です。続き"),
    ("ja:startend:quotation", {}, "「はい」", "はい"),
    ("ja:detectable_format:json_format", {}, '```json\n{"a": 1}\n```', "{a: 1}"),
    ("ja:combination:two_responses", {}, "一\n******\n二", "一\n******\n一"),
])
def test_checkers(kind: str, kwargs: dict, good: str, bad: str) -> None:
    assert CHECKERS[kind](good, kwargs)
    assert not CHECKERS[kind](bad, kwargs)


def test_empty_answer_fails() -> None:
    # 「〜を使わない」系の指示は空文字だと満たしてしまうので、空は不合格にする
    assert not check_instructions(" ", [{"id": "ja:punctuation:no_comma", "kwargs": {}}])


def test_is_japanese() -> None:
    assert is_japanese("北京の故宮は、明と清の皇帝が暮らした宮殿です。")
    assert is_japanese("`print` は値を表示します。\n```python\nprint('abc')\n```")
    assert not is_japanese("北京故宫是明清两代的皇家宫殿。")
    assert not is_japanese("The palace was built in 1420.")
    assert not is_japanese("故宮は明代の宫殿です。")  # 1文字の簡体字の混入 (宫)
    assert not is_japanese("")


def test_language_stats_ignores_japanese_kanji() -> None:
    # 日本でも使う字体 (国・学・会 など) は簡体字に数えない。国字も同じ
    assert language_stats("国会の学生が峠で働く")["n_simplified"] == 0
    assert language_stats("经济发展")["simplified"] == "经济发"


def test_grade() -> None:
    assert grade({"set": "jamc-qa", "answer": "B"}, "理由は…\n答え: B") == ("B", True)
    assert grade({"set": "lang-ja", "answer": ""}, "はい、わかりました。") == ("ok", True)
    assert grade({"set": "lang-ja", "answer": ""}, "") == (None, False)
