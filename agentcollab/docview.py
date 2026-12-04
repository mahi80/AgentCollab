"""A project document as a page. A document written in Markdown is drawn with its headings, lists, tables and
code. Its Mermaid diagrams are set aside, as text, for the page to have drawn in a frame that can reach nothing.

What a document says was written by a model, or pasted by a person from somewhere: none of it is HTML here.
Raw HTML in it shows as the text it is, a link goes only where a link may (no script, no file), and an image
is not fetched at all: a picture's address is loaded by the reader's browser from wherever the text says,
with whatever the text put into that address.
"""

from __future__ import annotations

from markdown_it import MarkdownIt
from markupsafe import Markup, escape

MARKDOWN = (".md", ".markdown")


def is_markdown(filename: str) -> bool:
    return (filename or "").lower().endswith(MARKDOWN)


def _fence(self, tokens, idx, options, env) -> str:    # pylint: disable=unused-argument
    token = tokens[idx]
    lang = (token.info or "").strip().split(" ")[0].lower()
    if lang == "mermaid":
        return (f'<figure class="diagram"><pre class="diagram-src" tabindex="0">{escape(token.content.rstrip())}'
                "</pre></figure>\n")
    return f'<pre class="code"><code>{escape(token.content)}</code></pre>\n'


def _link(self, tokens, idx, options, env) -> str:
    tokens[idx].attrSet("target", "_blank")
    tokens[idx].attrSet("rel", "noopener noreferrer nofollow")
    return self.renderToken(tokens, idx, options, env)


def _table_open(self, tokens, idx, options, env) -> str:   # pylint: disable=unused-argument
    return '<div class="tablewrap"><table class="grid">\n'      # a wide table scrolls by itself, not the page


def _table_close(self, tokens, idx, options, env) -> str:  # pylint: disable=unused-argument
    return "</table></div>\n"


def _renderer() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.disable("image")
    for name, rule in (("fence", _fence), ("link_open", _link), ("table_open", _table_open),
                       ("table_close", _table_close)):
        md.add_render_rule(name, rule)
    return md


_MD = _renderer()


def page(text: str, filename: str = "x.md", title: str = "") -> Markup:
    """The document as HTML: drawn from its Markdown, or, for any other file, its text as it is. `title`: the
    name the page already shows above it, so a first heading that only repeats it is left out."""
    text = text or ""
    if not is_markdown(filename):
        return Markup(f'<pre class="doc-plain">{escape(text)}</pre>')          # noqa: S704 # nosec B704 — escaped
    first, _, rest = text.lstrip().partition("\n")
    if title and first.startswith("#") and first.lstrip("#").strip().lower() == title.strip().lower():
        text = rest
    return Markup('<div class="doc">' + _MD.render(text) + "</div>")           # noqa: S704 # nosec B704 — html off
