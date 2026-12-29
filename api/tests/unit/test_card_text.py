"""Card references a model writes as text (`app.agents.card_text`): taken out of the stream,
even when split across chunks, and ordinary brackets left alone."""

from app.agents.card_text import CardTextFilter, strip, tidy


def run(chunks: list[str]) -> tuple[str, list[tuple[str, str]]]:
    f = CardTextFilter()
    shown: list[str] = []
    found: list[tuple[str, str]] = []
    for chunk in chunks:
        text, refs = f.feed(chunk)
        shown.append(text)
        found.extend(refs)
    shown.append(f.flush())
    return tidy("".join(shown)), found


def test_a_reference_is_taken_out_and_reported() -> None:
    text, found = run(
        [
            (
                "The top three are below.\n\n"
                "[people card: all people in Senior Backend Engineer, Payments]"
            )
        ]
    )
    assert text == "The top three are below."
    assert found == [("people", "all people in Senior Backend Engineer, Payments")]


def test_a_reference_split_across_chunks_is_still_found() -> None:
    text, found = run(["Here it is: [peo", "ple card: proposed people in ", "Designer] and more."])
    assert text == "Here it is: and more."
    assert found == [("people", "proposed people in Designer")]


def test_a_bare_reference_and_one_without_a_label() -> None:
    text, found = run(["Waiting on you: [needs card]"])
    assert (text, found) == ("Waiting on you:", [("needs", "")])


def test_ordinary_brackets_pass_through() -> None:
    text, found = run(["Scores [0 to 100] rank people. A list: [a, b", "] and [unclosed"])
    assert text == "Scores [0 to 100] rank people. A list: [a, b] and [unclosed"
    assert found == []


def test_strip_removes_references_from_finished_text() -> None:
    assert strip("Morning.\n\n[stats card: your searches]\n\nTwo replies came in.") == (
        "Morning.\n\nTwo replies came in."
    )
