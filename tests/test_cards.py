"""Pictures for posts: cards drawn from words, and uploads made ready for the networks."""
import io

import pytest

from agentcollab import cards

Image = pytest.importorskip("PIL.Image")


def test_a_headline_is_the_first_sentence_without_what_the_font_cannot_draw():
    assert cards.headline("Most pilots stall. Here is why 🚀 #AI") == "Most pilots stall."
    assert cards.clean("Save ₹500 today 🎉 https://x.io @shop #deal") == "Save Rs 500 today"
    assert cards.headline(" ".join(["word"] * 20)).endswith("…")


def test_a_card_fits_long_words_and_keeps_a_workspace_to_one_scheme():
    img = Image.open(io.BytesIO(cards.card("A much longer headline " * 6, "Zydus", "vajra.ink")))
    assert img.size == (1080, 1350) and img.format == "JPEG"
    assert cards.scheme("Zydus") == cards.scheme("Zydus")
    with pytest.raises(cards.CardError):
        cards.card("🚀🚀", "Zydus")


def test_an_upload_is_cropped_scaled_and_stripped():
    wide = io.BytesIO()
    Image.new("RGB", (4000, 1000), "blue").save(wide, "JPEG", exif=Image.Exif())
    out = Image.open(io.BytesIO(cards.ready(wide.getvalue())))
    assert out.width == 1440 and abs(out.width / out.height - 1.91) < 0.01 and not out.info.get("exif")
    small = io.BytesIO()
    Image.new("RGB", (200, 200)).save(small, "PNG")
    with pytest.raises(cards.CardError, match="too small"):
        cards.ready(small.getvalue())
    gif = io.BytesIO()
    Image.new("RGB", (800, 800)).save(gif, "GIF")
    with pytest.raises(cards.CardError, match="JPEG, PNG or WebP"):
        cards.ready(gif.getvalue())
