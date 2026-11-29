"""MkDocs hook: adds the generated register pages, so they always match the register maps."""

from mkdocs.structure.files import File, Files

from grobro.tools.register_docs import FAMILIES, family_page, index_page


def on_files(files: Files, config) -> Files:
    pages = {"registers/index.md": index_page()}
    pages.update({f"registers/{f.slug}.md": family_page(f) for f in FAMILIES})
    for path, content in pages.items():
        files.append(File.generated(config, path, content=content))
    return files
