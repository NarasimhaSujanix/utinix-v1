"""Upload filename safety: the OWASP extension and filename rules, one bypass per test."""

from __future__ import annotations

import inspect
import re

import pytest

from utinix.lens.internal import filename as filename_module
from utinix.lens.internal.failures import FailureReason, IngestionError
from utinix.lens.internal.filename import (
    EXECUTABLE_EXTENSIONS,
    MAX_NAME_CHARS,
    check_filename,
    generated_name,
)


def _refusal(name: str) -> str:
    with pytest.raises(IngestionError) as info:
        check_filename(name)
    assert info.value.reason is FailureReason.TYPE_NOT_ALLOWED
    assert re.fullmatch(r"[a-z][a-z0-9_]{0,63}", info.value.detail_code)
    assert len(name) < 3 or name not in str(info.value)  # I-1
    return info.value.detail_code


@pytest.mark.parametrize(
    ("name", "extension"),
    [
        ("tariff order 2026.pdf", ".pdf"),
        ("Circular-17_final.v2.PDF", ".pdf"),
        ("report.DocX", ".docx"),
        ("notes", ""),
        ("50% rebate.txt", ".txt"),
        ("\u091f\u0948\u0930\u093f\u092b \u0906\u0926\u0947\u0936.pdf", ".pdf"),  # Hindi
        ("\u0995\u09cd\u200d\u09b7.pdf", ".pdf"),  # Bengali with a zero-width joiner
    ],
)
def test_ordinary_names_pass(name: str, extension: str) -> None:
    assert check_filename(name).extension == extension


def test_display_name_is_the_decoded_name() -> None:
    assert check_filename("annual%20report.pdf").display_name == "annual report.pdf"


def test_the_name_is_not_in_the_repr() -> None:
    assert "secret" not in repr(check_filename("secret-9876543210.pdf"))


def test_no_refusal_carries_the_name() -> None:
    with pytest.raises(IngestionError) as info:
        check_filename("aadhaar-1234-5678-9012:stream.pdf")
    assert "1234" not in str(info.value)
    assert "aadhaar" not in str(info.value)


# One name for every slug the module can raise.
_ONE_NAME_PER_SLUG = [
    ("a" * (MAX_NAME_CHARS + 1) + ".pdf", "filename_too_long"),
    ("a\tb.pdf", "filename_control_character"),
    ("a%c0%afb.pdf", "filename_bad_encoding"),  # all continuation bytes, not UTF-8
    ("a%c0%efb.pdf", "filename_bad_encoding"),  # read only by a decoder that masks
    ("a%252525252541.pdf", "filename_encoded_too_deep"),
    ("a/b.pdf", "filename_path_separator"),
    ("a\u2215b.pdf", "filename_path_separator"),
    ("a%E2%88%95b.pdf", "filename_path_separator"),
    ("a\u200eb.pdf", "filename_format_character"),
    ("a\ue000b.pdf", "filename_invalid_character"),
    ("a:b.pdf", "filename_colon"),
    ("a<b.pdf", "filename_reserved_character"),
    ("", "filename_empty"),
    (" a.pdf", "filename_edge_space"),
    (".env", "filename_hidden"),
    ("-rf.pdf", "filename_leading_hyphen"),
    ("a.pdf.", "filename_trailing_period"),
    ("a..pdf", "filename_sequential_periods"),
    ("CON", "filename_reserved_name"),
    ("a.p-df", "filename_bad_extension"),
    ("a.php.pdf", "filename_double_extension"),
    ("a.pdf%2Eexe", "filename_encoded_extension"),
]


@pytest.mark.parametrize(("name", "slug"), _ONE_NAME_PER_SLUG)
def test_a_refusal_carries_no_other_exception(name: str, slug: str) -> None:
    # I-1: an exception caught on the way holds the decoded bytes of the name, and both
    # `__context__` and `__cause__` are followed by whatever logs or reports the refusal.
    with pytest.raises(IngestionError) as info:
        check_filename(name)
    assert info.value.detail_code == slug
    assert info.value.__context__ is None
    assert info.value.__cause__ is None


def test_every_slug_the_module_raises_has_a_name_above() -> None:
    raised = set(re.findall(r'_refuse\("(\w+)"\)', inspect.getsource(filename_module)))
    assert raised == {slug for _, slug in _ONE_NAME_PER_SLUG}


# ------------------------------------------------------------------ OWASP: extension validation


def test_double_extension_with_an_executable_inside() -> None:
    assert _refusal("shell.php.pdf") == "filename_double_extension"
    assert _refusal("setup.EXE.txt") == "filename_double_extension"
    assert _refusal("macro.docm.docx") == "filename_double_extension"


def test_a_harmless_inner_period_is_not_a_double_extension() -> None:
    assert check_filename("order.2026.rev3.pdf").extension == ".pdf"


def test_null_byte_raw_and_encoded() -> None:
    assert _refusal("shell.php\x00.pdf") == "filename_control_character"
    assert _refusal("shell.php%00.pdf") == "filename_control_character"
    assert _refusal("shell.php%2500.pdf") == "filename_control_character"


def test_case_is_folded() -> None:
    assert check_filename("a.PdF").extension == ".pdf"
    assert _refusal("x.pHp.pdf") == "filename_double_extension"


def test_alternative_server_extensions_are_executable() -> None:
    assert {"phtml", "php5", "pht", "jspx", "aspx", "asp", "jsp"} <= EXECUTABLE_EXTENSIONS


def test_common_executable_and_script_types_are_listed() -> None:
    windows = "pif chm hta scr cpl lnk msi msp bat cmd com exe dll sys reg inf"
    scripts = "ps1 psm1 vbs vbe js jse wsf wsh cgi pl py rb sh bash jar"
    servers = "jsp jspx asp aspx ashx cer php3 php4 php5 phtml phar htaccess"
    assert set(f"{windows} {scripts} {servers}".split()) <= EXECUTABLE_EXTENSIONS


def test_executable_extensions_are_lower_case_without_a_period() -> None:
    assert all(entry == entry.lower().strip(". ") for entry in EXECUTABLE_EXTENSIONS)


def test_an_image_or_page_format_is_not_an_executable() -> None:
    # They are the allowlist's business; listing them here would refuse `logo.svg.png`.
    assert EXECUTABLE_EXTENSIONS.isdisjoint({"svg", "html", "htm", "xml", "pdf", "txt"})
    assert check_filename("logo.svg.png").extension == ".png"


@pytest.mark.parametrize("inner", ["pif", "chm", "hlp", "msc", "shtml", "pyw", "wsc", "url"])
def test_a_less_common_executable_inside_a_double_extension(inner: str) -> None:
    assert _refusal(f"x.{inner}.pdf") == "filename_double_extension"


@pytest.mark.parametrize(
    "name",
    [
        "shell.asp;.jpg",  # IIS reads the extension up to the semicolon
        "shell.asp;x.jpg",
        "shell.ASP ;.jpg",
        "a.php;foo.bar.pdf",
        "shell.asp%3B.jpg",
        "shell.asp\u037e.jpg",  # the Greek question mark folds to a semicolon
        "shell.asp;x y",  # no extension at all, so the last part is checked too
    ],
)
def test_an_executable_cut_short_by_a_semicolon(name: str) -> None:
    assert _refusal(name) == "filename_double_extension"


def test_a_semicolon_elsewhere_is_an_ordinary_character() -> None:
    assert check_filename("notes; draft.v2.pdf").extension == ".pdf"
    assert check_filename("minutes.item 3; item 4.pdf").extension == ".pdf"


def test_ntfs_alternate_data_stream() -> None:
    assert _refusal("shell.asp:.jpg") == "filename_colon"
    assert _refusal("shell.php::$DATA") == "filename_colon"
    assert _refusal("a\uff1a.pdf") == "filename_colon"  # full-width colon folds to ASCII


def test_extension_that_changes_when_decoded() -> None:
    assert _refusal("a.pdf%2Eexe") == "filename_encoded_extension"


def test_decoding_deeper_than_any_client_does() -> None:
    assert _refusal("a%252525252541.pdf") == "filename_encoded_too_deep"


@pytest.mark.parametrize(
    "name",
    [
        "15%above target.pdf",  # AB is a lone continuation byte
        "10%deposit.pdf",  # DE is a lead byte with nothing after it
        "50%faster.pdf",  # FA led a five-byte form in RFC 2279; alone it is nothing
        "5%edited 10%fee.pdf",
        "a%ff%fe.pdf",  # bytes no UTF-8 sequence contains
        "a%e0%a4 b.pdf",  # a three-byte sequence cut short
        "100% final.pdf",
        "50%.pdf",
        "5%",
        "a%\u0662\u0665b.pdf",  # Arabic-Indic digits are not hexadecimal digits
        "a%e2%82b%ac.pdf",
    ],
)
def test_a_percent_sign_that_encodes_nothing_is_an_ordinary_character(name: str) -> None:
    assert check_filename(name).display_name == name


@pytest.mark.parametrize(
    "name",
    [
        "x%c0%ef.pdf",  # C0 EF: the low six bits of EF are `/`
        "x%c1%dc.pdf",  # reverse solidus
        "x%c0%6f.pdf",  # the second byte is the letter `o`, masked it is `/`
        "x%c0%ee%c0%ee%c0%efetc.pdf",  # `../`
        "a%c0%eeexe.pdf",  # full stop
        "x%e0%80%6f.pdf",  # three bytes, the last one not a continuation byte
        "x%e0%c0%ef.pdf",  # three bytes, the middle one not
        "x%f0%80%c0%ef.pdf",  # four bytes
        "x%c0%00.pdf",  # NUL
        "x\uff05c0\uff05ef.pdf",  # the same under full-width percent signs
        "x%25c0%25ef.pdf",  # and under a second encoding
    ],
)
def test_bytes_a_masking_decoder_reads_as_ascii_are_refused(name: str) -> None:
    # A decoder that takes the low six bits of whatever follows a lead byte, without checking
    # that it is a continuation byte, reads an ASCII character out of each of these.
    assert _refusal(name) == "filename_bad_encoding"


@pytest.mark.parametrize(
    "name",
    [
        "a%c3%28b.pdf",  # masked it is U+00E8
        "a%e2%82%41.pdf",
        "a%c3%e9b.pdf",
        "x%ef%bc%4f.pdf",  # masked it is a full-width solidus, which the fold makes `/`
        "x%c0o.pdf",  # C0 and a letter as typed: the same bytes as `%c0%6f`
        "a%c0nexe.pdf",
        "a.php%c0@.jpg",
        "x%C1.pdf",
    ],
)
def test_a_broken_sequence_and_a_byte_no_utf8_holds_are_refused(name: str) -> None:
    assert _refusal(name) == "filename_bad_encoding"


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("x%2\u1e1fy.pdf", "filename_path_separator"),  # f with a dot above: `%2f` decomposed
        ("x%5\u0107y.pdf", "filename_path_separator"),  # c with an acute: `%5c`
        ("x%0\u00c9y.pdf", "filename_control_character"),
        ("x%2%E1%B8%9Fy.pdf", "filename_path_separator"),  # the letter itself encoded
    ],
)
def test_an_escape_that_decomposition_completes_is_followed(name: str, slug: str) -> None:
    assert _refusal(name) == slug


@pytest.mark.parametrize(
    "name", ["caf\u00e9 50%.pdf", "\ud55c\uae00 \ubb38\uc11c.pdf", "\u0921\u093c\u093e\u0915.pdf"]
)
def test_names_that_only_decompose_are_ordinary(name: str) -> None:
    assert check_filename(name).extension == ".pdf"


@pytest.mark.parametrize(
    "name",
    [
        "caf\u00e9\u200dx.pdf",
        "e\u0301\u200de.pdf",
        "\u0414\u200d\u0430.pdf",
        "NUL\u034f\u200c.pdf",
    ],
)
def test_a_joiner_outside_the_scripts_that_use_one_is_refused(name: str) -> None:
    assert _refusal(name) == "filename_format_character"


def test_a_display_name_is_not_an_input() -> None:
    # The fold writes U+2044 for one half; as given, that character is refused.
    shown = check_filename("\u00bd share.pdf").display_name
    assert _refusal(shown) == "filename_path_separator"


@pytest.mark.parametrize("name", ["Dy. Reg", "Letter to Dept. App", "Order No. 15 of 2024"])
def test_a_word_after_a_period_is_not_an_executable_part(name: str) -> None:
    assert check_filename(name).extension == ""


@pytest.mark.parametrize("name", ["shell.asp;x y", "a.cdx;.jpg", "a.htr;.jpg", "a.idc;.jpg"])
def test_script_parts_iis_runs_are_refused(name: str) -> None:
    assert _refusal(name) == "filename_double_extension"


@pytest.mark.parametrize(
    "name",
    [
        "..%c0%af..%c0%afetc%c0%afpasswd",  # overlong solidus, two bytes
        "a%c0%aepdf",  # overlong full stop
        "a%C1%9Cb.pdf",  # overlong reverse solidus
        "a%c0%80.pdf",  # overlong NUL ("modified UTF-8")
        "a%e0%80%afb.pdf",  # overlong solidus, three bytes
        "a%e0%9f%bfb.pdf",  # the last overlong three-byte form
        "a%f0%80%80%afb.pdf",  # four bytes
        "a%f0%8f%bf%bfb.pdf",
        "a%f8%80%80%80%afb.pdf",  # five bytes
        "a%fc%80%80%80%80%afb.pdf",  # six bytes
        "a%ed%a0%80b.pdf",  # a surrogate (CESU-8)
        "a%f4%90%80%80b.pdf",  # past U+10FFFF
        "a%25c0%25afb.pdf",  # an overlong form under a second encoding
        "a%c0%25afb.pdf",
        "15%above%c0%af.pdf",  # after an escape that stays literal
    ],
)
def test_an_encoding_only_a_lenient_decoder_accepts_is_refused(name: str) -> None:
    assert _refusal(name) == "filename_bad_encoding"


def test_a_real_escape_next_to_a_literal_percent_is_still_decoded() -> None:
    assert _refusal("10%de.%2fposit.pdf") == "filename_path_separator"
    assert _refusal("10%de%2fposit.pdf") == "filename_bad_encoding"  # DE and the byte it needs
    assert _refusal("15%ab%00.pdf") == "filename_control_character"
    assert check_filename("15%above%20target.pdf").display_name == "15%above target.pdf"
    assert check_filename("%E0%A4%95 10%deposit.pdf").display_name == "\u0915 10%deposit.pdf"


# ------------------------------------------------------------------ folding and decoding, any order


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("a\uff052Eexe.pdf", "filename_double_extension"),  # full-width percent sign
        ("a\ufe6a2Eexe.pdf", "filename_double_extension"),  # small percent sign
        ("a%\uff12\uff25exe.pdf", "filename_double_extension"),  # full-width hex digits
        ("a%EF%BC%852Eexe.pdf", "filename_double_extension"),  # the percent sign itself encoded
        ("a\uff052fb.pdf", "filename_path_separator"),
        ("a\uff0500.pdf", "filename_control_character"),
        ("a\uff05252e\uff05252e.pdf", "filename_sequential_periods"),
        ("a.pdf\uff052Eexe", "filename_encoded_extension"),
        ("a\uff05c0\uff05af.pdf", "filename_bad_encoding"),
    ],
)
def test_an_escape_that_exists_only_after_folding_is_decoded(name: str, slug: str) -> None:
    assert _refusal(name) == slug


def test_a_folded_percent_sign_that_encodes_nothing_passes() -> None:
    assert check_filename("50\uff05 off.pdf").display_name == "50% off.pdf"


def test_an_escape_that_folding_would_compose_away_is_decoded_first() -> None:
    # NFKC joins the `f` and the combining dot into one letter, which hides `%2f` from a
    # check that folds first; a reader that decodes first still gets the solidus.
    assert _refusal("a%2f\u0307b.pdf") == "filename_path_separator"
    assert _refusal("a%5c\u0327b.pdf") == "filename_path_separator"  # `c` and a cedilla


def test_folded_escapes_count_towards_the_depth_limit() -> None:
    assert _refusal("a\uff05252525252541.pdf") == "filename_encoded_too_deep"
    assert check_filename("a\uff05252541.pdf").display_name == "aA.pdf"


@pytest.mark.parametrize(
    "char",
    [
        *("\uff0f", "\uff3c", "\ufe68", "\u2100"),  # these fold to a separator ("a/c")
        *("\u2044", "\u2215", "\u2216", "\u29f5", "\u29f8", "\u29f9"),  # these only look like one
    ],
)
def test_separator_lookalikes(char: str) -> None:
    assert _refusal(f"a{char}b.pdf") == "filename_path_separator"


@pytest.mark.parametrize(
    "name",
    [
        "a%E2%88%95b.pdf",  # division slash
        "a%E2%81%84b.pdf",  # fraction slash
        "a%E2%A7%B8b.pdf",  # big solidus
        "a%25E2%2588%2595b.pdf",
        "a\uff05E2\uff0588\uff0595b.pdf",  # under full-width percent signs
        "10\u33a7 a%E2%88%95b.pdf",  # next to a division slash the fold writes
        "1\u00bd a%E2%81%84b.pdf",
    ],
)
def test_an_encoded_separator_lookalike_is_refused(name: str) -> None:
    assert _refusal(name) == "filename_path_separator"


@pytest.mark.parametrize(
    "square", ["\u33a7", "\u33a8", "\u33ae", "\u33af", "\u33c6", "\u33de", "\u33df"]
)
def test_a_cjk_unit_square_is_not_a_separator(square: str) -> None:
    # NFKC writes metres per second as `m`, U+2215, `s`: a division slash the sender never typed.
    assert check_filename(f"wind 10{square}.pdf").extension == ".pdf"
    assert check_filename(f"wind%2010{square}.pdf").extension == ".pdf"


def test_a_unit_square_is_shown_folded() -> None:
    assert check_filename("wind 10\u33a7.pdf").display_name == "wind 10m\u2215s.pdf"
    assert check_filename("wind 10%E3%8E%A7.pdf").display_name == "wind 10m\u2215s.pdf"


@pytest.mark.parametrize("fraction", ["\u00bd", "\u00be", "\u2153", "\u215b", "\u2189"])
def test_a_vulgar_fraction_is_not_a_separator(fraction: str) -> None:
    # NFKC writes one half as `1`, U+2044 FRACTION SLASH, `2`.
    assert check_filename(f"1{fraction} inch pipe.pdf").extension == ".pdf"


@pytest.mark.parametrize("char", ["\u2236", "\ua789"])
def test_a_colon_lookalike_is_accepted(char: str) -> None:
    # By design: the ratio sign and the modifier letter colon name no stream on NTFS.
    assert check_filename(f"a{char}b.pdf").extension == ".pdf"


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("a\uff0eexe\uff0epdf", "filename_double_extension"),  # full-width full stop
        ("a\u2024php\u2024pdf", "filename_double_extension"),  # one dot leader
        ("a\ufe52exe\ufe52pdf", "filename_double_extension"),  # small full stop
        ("\uff0ehtaccess", "filename_hidden"),
        ("a.pdf\uff0e", "filename_trailing_period"),
        ("report\u2025pdf", "filename_sequential_periods"),  # two dot leader
        ("report\u2026pdf", "filename_sequential_periods"),  # horizontal ellipsis
        ("a\ufe55b.pdf", "filename_colon"),  # small colon
        ("a\uff1cb.pdf", "filename_reserved_character"),  # full-width less-than
        ("a\uff0ab.pdf", "filename_reserved_character"),  # full-width asterisk
        ("\uff0drf.pdf", "filename_leading_hyphen"),
        ("a.pdf\u00a0", "filename_edge_space"),  # no-break space folds to a space
        ("\u3000a.pdf", "filename_edge_space"),  # ideographic space
        ("\uff23\uff2f\uff2e.pdf", "filename_reserved_name"),  # CON in full-width letters
        ("\uff4e\uff55\uff4c", "filename_reserved_name"),
        ("COM\u00b9.txt", "filename_reserved_name"),  # superscript one: Windows reserves it too
        ("x.\u212aSH.pdf", "filename_double_extension"),  # Kelvin sign folds to K
    ],
)
def test_checks_see_the_folded_name(name: str, slug: str) -> None:
    assert _refusal(name) == slug


def test_case_folding_cannot_invent_an_extension() -> None:
    # A sharp s case-folds to `ss`: the name does not end in `.class`, so it is not given it.
    assert _refusal("a.cla\u00df") == "filename_bad_extension"
    assert _refusal("a.cla\u1e9e") == "filename_bad_extension"
    assert _refusal("a.p\u0131f") == "filename_bad_extension"  # dotless i


def test_extension_must_be_alphanumeric_and_short() -> None:
    assert _refusal("a.p-df") == "filename_bad_extension"
    assert _refusal("a.pdf;") == "filename_bad_extension"
    assert _refusal("a.abcdefghijk") == "filename_bad_extension"


@pytest.mark.parametrize(
    "name",
    [
        "Order No. 15 of 2024",
        "Order%20No.%2015%20of%202024",  # the same name as a browser may send it
        "Order No.\u300015 of 2024",  # an ideographic space
        "a.p df",
        "minutes v1.2 final draft",
    ],
)
def test_text_with_a_space_after_the_last_period_is_not_an_extension(name: str) -> None:
    # The name has no extension: CHAT refuses that for its own reason, KNOWLEDGE accepts it.
    assert check_filename(name).extension == ""


def test_a_name_without_an_extension_keeps_its_words() -> None:
    assert check_filename("Order%20No.%2015 of 2024").display_name == "Order No. 15 of 2024"


def test_a_space_does_not_hide_a_real_extension() -> None:
    # The last part has no space in it, so it is the extension and the allowlist judges it.
    assert check_filename("report.pdf .exe").extension == ".exe"
    assert _refusal("a.exe ") == "filename_edge_space"
    assert _refusal("a.exe\u00a0") == "filename_edge_space"
    assert _refusal("a.exe%20") == "filename_edge_space"
    assert _refusal("a.php .jpg") == "filename_double_extension"
    assert _refusal("a.exe. final draft") == "filename_double_extension"


def test_an_extension_that_exists_only_once_decoded_is_still_refused() -> None:
    assert _refusal("Order No. 15%2Epdf") == "filename_encoded_extension"
    assert _refusal("a.x%2Epdf") == "filename_encoded_extension"
    # Decoded first this is `a.` and a combining dot before `exe`; folded first the escape is
    # gone and there is no period at all. The two readings do not agree.
    assert _refusal("a%2e\u0307exe") == "filename_encoded_extension"


# ------------------------------------------------------------------ OWASP: filename safety


@pytest.mark.parametrize(
    "name",
    ["../../etc/passwd", "..\\..\\boot.ini", "a/b.pdf", "a\\b.pdf", "..%2f..%2fetc%2fpasswd"],
)
def test_path_traversal(name: str) -> None:
    assert _refusal(name) == "filename_path_separator"


def test_full_width_solidus_is_a_separator() -> None:
    assert _refusal("a\uff0fb.pdf") == "filename_path_separator"


def test_sequential_periods_without_a_separator() -> None:
    assert _refusal("report..pdf") == "filename_sequential_periods"


def test_hidden_file_and_server_configuration_names() -> None:
    assert _refusal(".htaccess") == "filename_hidden"
    assert _refusal(".env") == "filename_hidden"


def test_leading_hyphen_reads_as_an_option() -> None:
    assert _refusal("-rf.pdf") == "filename_leading_hyphen"


def test_edge_spaces_and_trailing_period() -> None:
    assert _refusal(" a.pdf") == "filename_edge_space"
    assert _refusal("a.pdf ") == "filename_edge_space"
    assert _refusal("a.pdf.") == "filename_trailing_period"


@pytest.mark.parametrize("name", ["CON", "nul.pdf", "COM1.txt", "Lpt9.tar.gz", "aux .pdf"])
def test_windows_device_names(name: str) -> None:
    assert _refusal(name) == "filename_reserved_name"


def test_a_name_that_only_starts_like_a_device_passes() -> None:
    assert check_filename("console.pdf").extension == ".pdf"


@pytest.mark.parametrize("char", list('<>"|?*'))
def test_reserved_characters(char: str) -> None:
    assert _refusal(f"a{char}b.pdf") == "filename_reserved_character"


def test_control_characters_and_line_breaks() -> None:
    assert _refusal("a\tb.pdf") == "filename_control_character"
    assert _refusal("a\nb.pdf") == "filename_control_character"
    assert _refusal("a\u2028b.pdf") == "filename_control_character"
    assert _refusal("a\x7fb.pdf") == "filename_control_character"
    assert _refusal("a\u1680b.pdf") == "filename_control_character"  # a space no fold removes


@pytest.mark.parametrize("name", ["interest 8%12 months.pdf", "interest 8\uff0512 months.pdf"])
def test_a_percent_sign_before_two_hex_digits_is_an_escape(name: str) -> None:
    # By design: `%12` is a live escape for a control character to whatever decodes the name,
    # however innocently it was typed.
    assert _refusal(name) == "filename_control_character"


@pytest.mark.parametrize(
    "name",
    [
        "a<\u0338b.pdf",  # NFKC composes `<` and the combining solidus into U+226E
        "a>\u0338b.pdf",
        "a%3c\u0338b.pdf",
        "a%3e\u0338b.pdf",
        "a\uff1c\u0338b.pdf",  # full-width less-than: only the folded name has U+226E
        "a%253c\u0338b.pdf",
        "a\u226eb.pdf",  # already composed: a filesystem that decomposes writes `<` back
        "a\u226fb.pdf",
        "a%E2%89%AEb.pdf",
    ],
)
def test_a_character_the_fold_composes_away_is_still_seen(name: str) -> None:
    assert _refusal(name) == "filename_reserved_character"


@pytest.mark.parametrize("space", ["\u00a0", "\u2009", "\u202f", "\u3000"])
def test_a_space_the_fold_makes_ordinary_passes(space: str) -> None:
    assert check_filename(f"tariff{space}order.pdf").display_name == "tariff order.pdf"


def test_bidirectional_override_cannot_disguise_an_extension() -> None:
    # Displays as "invoice-exe.pdf" while the name really ends in "fdp.exe".
    assert _refusal("invoice-\u202efdp.exe") == "filename_format_character"
    assert _refusal("a\u200eb.pdf") == "filename_format_character"
    assert _refusal("a\ufeffb.pdf") == "filename_format_character"


@pytest.mark.parametrize(
    "name",
    [
        "a.p\u200chp.pdf",  # inside an extension
        "CON\u200c.pdf",  # after a device name
        "N\u200dUL.pdf",
        "\u200dreport.pdf",  # at the start
        "report\u200d.pdf",
        "report.\u200cpdf",  # after a period
        "tariff \u200dorder.pdf",  # after a space
        "order 1\u200d2.pdf",  # after a digit
        "\u0967\u200d.pdf",  # after a Devanagari digit
        "\u0915\u200d\u200d\u0937.pdf",  # after another joiner
        "\uff2e\u200dUL.pdf",  # after a full-width letter, which folds to ASCII
        "N%E2%80%8DUL.pdf",
    ],
)
def test_a_joiner_outside_a_script_that_uses_one_is_refused(name: str) -> None:
    assert _refusal(name) == "filename_format_character"


@pytest.mark.parametrize(
    "name",
    [
        "\u0915\u094d\u200d\u0937.pdf",  # Devanagari: after a virama, a mark
        "\u0995\u09cd\u200d\u09b7.pdf",  # Bengali
        "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645.pdf",  # Persian: after a letter
        "%E0%A4%95%E0%A5%8D%E2%80%8D%E0%A4%B7.pdf",
    ],
)
def test_a_joiner_after_a_letter_or_mark_of_its_script_passes(name: str) -> None:
    assert check_filename(name).extension == ".pdf"


def test_private_use_and_unassigned_code_points() -> None:
    assert _refusal("a\ue000b.pdf") == "filename_invalid_character"
    assert _refusal("a\U000e0fffb.pdf") == "filename_invalid_character"


def test_empty_and_blank() -> None:
    assert _refusal("") == "filename_empty"
    assert _refusal("%20") == "filename_empty"


def test_length_limits_in_characters_and_bytes() -> None:
    assert check_filename("a" * (MAX_NAME_CHARS - 4) + ".pdf").extension == ".pdf"
    assert _refusal("a" * (MAX_NAME_CHARS - 3) + ".pdf") == "filename_too_long"
    # 100 Devanagari letters are 300 bytes: inside the character limit, past the byte limit.
    assert _refusal("\u0915" * 100 + ".pdf") == "filename_too_long"


def test_an_oversized_name_is_refused_before_any_other_work() -> None:
    # Past the cap nothing is folded, decoded or scanned, so the separator is never reached.
    assert _refusal("a/" + "b" * (8 * MAX_NAME_CHARS)) == "filename_too_long"
    assert _refusal("%25" * 10_000 + "41.pdf") == "filename_too_long"


def test_a_decomposed_name_is_measured_after_folding() -> None:
    # A macOS client sends accents decomposed: 240 characters here, 120 once composed.
    name = "e\u0301" * 120 + ".pdf"
    assert len(name) > MAX_NAME_CHARS
    assert check_filename(name).display_name == "\u00e9" * 120 + ".pdf"


# ------------------------------------------------------------------ generated storage names


def test_generated_name_keeps_nothing_of_the_upload() -> None:
    first, second = generated_name(".pdf"), generated_name(".pdf")
    assert first != second
    assert first.endswith(".pdf")
    assert len(first) == 32 + len(".pdf")
    assert all(char in "0123456789abcdef" for char in first[:32])


def test_generated_name_without_an_extension() -> None:
    assert len(generated_name()) == 32


@pytest.mark.parametrize("extension", ["pdf", ".p/df", ".PDF", "..", ".abcdefghijk"])
def test_generated_name_refuses_an_unchecked_extension(extension: str) -> None:
    with pytest.raises(ValueError, match="check_filename"):
        generated_name(extension)
