
"""
Markdown/HTML exporter for blocks used in Hugo page generation.

This module provides HugoExporter, which serializes Block objects into Markdown or HTML for Hugo static site generation.
"""
import html
import os
import re
import yaml
import math
from report_generator.blocks import *

class HugoExporter:
    """
    Serializes Block objects into Markdown or HTML for Hugo static site generation.

    Usage:
        exporter = HugoExporter()
        md_content = exporter.serialize(page_block)
    """
    def serialize(self, block: Block) -> str:
        """
        Serializes a Block object to Markdown/HTML string.

        Args:
            block (Block): The block to serialize.

        Returns:
            str: Markdown/HTML representation of the block.

        Raises:
            ValueError: If block type is not supported.
        """
        method = getattr(self, f'_serialize_{type(block).__name__.lower()}', None)
        if method:
            return method(block)
        raise ValueError(f'Unsupported block type: {type(block)}')

    def _serialize_textblock(self, block: TextBlock) -> str:
        """
        Serializes a TextBlock to Markdown.

        Args:
            block (TextBlock): The text block to serialize.

        Returns:
            str: Markdown representation of the text block.
        """
        text = block.text
        if block.code:
            text = f'`{text}`'
        if block.bold:
            text = f'**{text}**'
        if block.italic:
            text = f'*{text}*'
        if block.paragraph:
            text = f'{text}\n'
        return text

    def _serialize_headingblock(self, block: HeadingBlock) -> str:
        """
        Serializes a HeadingBlock to Markdown.

        Args:
            block (HeadingBlock): The heading block to serialize.

        Returns:
            str: Markdown representation of the heading block.
        """
        hashes = '#' * block.level
        if isinstance(block.text, TextBlock) or isinstance(block.text, LinkBlock):
            text = self.serialize(block.text).rstrip('\n')
        elif isinstance(block.text, str):
            text = block.text
        else:
            raise ValueError('HeadingBlock text must be a TextBlock or string')
        return f'{hashes} {text}\n'

    def _serialize_listblock(self, block: ListBlock, indent: int = 0) -> str:
        """
        Serializes a ListBlock to Markdown.

        Args:
            block (ListBlock): The list block to serialize.

        Returns:
            str: Markdown representation of the list block.
        """
        lines = []
        for i, item in enumerate(block.items):
            prefix = f'{i+1}.' if block.ordered else '-'
            if isinstance(item, ListBlock):
                item_md = self._serialize_listblock(item, indent + 2).rstrip('\n')
                lines.append(item_md)
            else:
                item_md = self.serialize(item).rstrip('\n')
                lines.append(' ' * indent + f'{prefix} {item_md}')
        return '\n'.join(lines) + '\n'

    def _serialize_tableblock(self, block: TableBlock) -> str:
        """
        Serializes a TableBlock to Markdown or HTML.

        Args:
            block (TableBlock): The table block to serialize.

        Returns:
            str: Markdown or HTML representation of the table block.
        """
        def _wrap_colfilter(inner: str, selected: list[int] | None = None) -> str:
            if not getattr(block, 'colfilter', False):
                return inner
            inner = inner.strip('\n')
            if not inner:
                return ''

            selected = [i for i in (selected or []) if isinstance(i, int) and i >= 0]
            if selected:
                # Pass 1-based indices to the shortcode for UI default selection.
                selected_1_based = ','.join(str(i + 1) for i in selected)
                return f'{{{{< colfilter selected="{selected_1_based}" >}}}}\n{inner}\n{{{{< /colfilter >}}}}\n'
            return f'{{{{< colfilter >}}}}\n{inner}\n{{{{< /colfilter >}}}}\n'

        def _compute_selected_indices(headers: list[str]) -> list[int] | None:
            cols = getattr(block, 'include_columns', None)
            if not cols:
                return None
            n = len(headers)
            int_cols = [c for c in cols if isinstance(c, int)]
            str_cols = [c for c in cols if isinstance(c, str)]

            selected: list[int] = []
            if int_cols:
                # Heuristic: if all provided ints are within 1..N and none is 0, treat as 1-based.
                one_based = (0 not in int_cols) and all(1 <= c <= n for c in int_cols)
                for c in int_cols:
                    idx = (c - 1) if one_based else c
                    if 0 <= idx < n:
                        selected.append(idx)

            if str_cols:
                header_to_idx = {h: i for i, h in enumerate(headers)}
                for name in str_cols:
                    if name in header_to_idx:
                        selected.append(header_to_idx[name])

            # De-duplicate while preserving order
            seen = set()
            out: list[int] = []
            for i in selected:
                if i not in seen:
                    seen.add(i)
                    out.append(i)
            return out

        def _serialize_table_cell_value(value) -> str:
            if value is None:
                return ''
            if isinstance(value, float) and math.isnan(value):
                return ''

            # Markdown pipe tables are single-line per row. If we serialize nested
            # ExpandBlock/CompositeBlock using the normal markdown path, fenced code
            # blocks get broken by the '\n' -> '<br>' normalization and Hugo renders
            # them as inline <code> (the original bug).
            #
            # For table cells we therefore serialize to a single-line HTML fragment,
            # emitting CodeBlock as <pre><code> and encoding newlines as '&#10;'.

            def _escape_html_for_table(text: str, *, quote: bool = False) -> str:
                # Avoid raw '|' in markdown table rows (even inside HTML) by encoding
                # it as a character reference.
                return html.escape(text, quote=quote).replace('|', '&#124;')

            def _serialize_codeblock_inline(code_block: CodeBlock) -> str:
                lang = code_block.language or ''
                code = code_block.code or ''
                code = code.replace('\r\n', '\n').replace('\r', '\n')
                # Even though this is emitted inside <code>, Goldmark can still
                # apply emphasis parsing in table cells in some cases. Encoding
                # '_' and '*' avoids accidental <em> insertion.
                code = _escape_html_for_table(code, quote=False)
                code = code.replace('_', '&#95;').replace('*', '&#42;')
                code = code.replace('\n', '&#10;')
                if lang:
                    lang_escaped = _escape_html_for_table(lang, quote=True)
                    class_attr = f' class="language-{lang_escaped}"'
                    data_lang_attr = f' data-lang="{lang_escaped}"'
                else:
                    class_attr = ''
                    data_lang_attr = ''

                # Match the structure Hugo/Hextra normally emits (Chroma wrapper).
                # This lets Hextra's existing CSS style code blocks consistently,
                # especially inside table cells.
                pre_style = 'background-color:#fff;-moz-tab-size:4;-o-tab-size:4;tab-size:4;'
                return (
                    '<div class="hextra-code-block hx:relative hx:mt-6 hx:first:mt-0 hx:group/code">'
                    '<div><div class="highlight">'
                    f'<pre tabindex="0" style="{pre_style}"><code{class_attr}{data_lang_attr}>{code}</code></pre>'
                    '</div></div></div>'
                )

            def _serialize_block_inline(block_value: Block) -> str:
                if isinstance(block_value, AnchorBlock):
                    anchor_id = _escape_html_for_table(str(block_value.anchor_id), quote=True)
                    return f'<span id="{anchor_id}" class="lepus-anchor-offset"></span>'
                if isinstance(block_value, CodeBlock):
                    return _serialize_codeblock_inline(block_value)
                if isinstance(block_value, ExpandBlock):
                    open_attr = " open" if getattr(block_value, "expanded", False) else ""
                    title = _escape_html_for_table(str(block_value.title), quote=False)
                    inner = _serialize_block_inline(block_value.content)
                    return f'<details class="custom-details"{open_attr}><summary>{title}</summary>{inner}</details>'
                if isinstance(block_value, CompositeBlock):
                    parts = [_serialize_block_inline(b) for b in block_value.blocks]
                    parts = [p for p in parts if p]
                    delim = getattr(block_value, 'delimiter', '\n') or ''
                    if delim == '':
                        joiner = ''
                    elif '\n\n' in delim:
                        joiner = '<br><br>'
                    elif '\n' in delim:
                        joiner = '<br>'
                    else:
                        joiner = _escape_html_for_table(delim, quote=False)
                    return joiner.join(parts)

                # Fallback: keep it single-line by converting newlines to <br>.
                # CodeBlock is handled above, so fenced code won't appear here.
                return self.serialize(block_value).replace('\n', '<br>').strip()

            if isinstance(value, Block):
                return _serialize_block_inline(value)
            return str(value).replace('\n', '<br>').strip()

        if block.vertical and block.headers and block.rows:
            headers = block.headers
            rows = block.rows
            if not rows or len(rows) == 0:
                return ''
            values = rows[0]

            selected = _compute_selected_indices(headers)
            if selected is not None:
                headers = [headers[i] for i in selected]
                values = [values[i] for i in selected if i < len(values)]

            md = '| Key | Value |\n'
            md += '| :--- | :--- |\n'
            for h, v in zip(headers, values):
                v_str = _serialize_table_cell_value(v).replace('|', '\\|')
                md += f'| {h} | {v_str} |\n'
            return _wrap_colfilter(md)
        if block.headers and block.rows:
            headers = block.headers
            rows = block.rows

            selected = _compute_selected_indices(headers)
            # When colfilter UI is enabled, include all columns in the table so
            # users can toggle them on/off; include_columns only controls default
            # checkbox state.
            if selected is not None and not getattr(block, 'colfilter', False):
                headers = [headers[i] for i in selected]
                filtered_rows = []
                for row in rows:
                    filtered_rows.append([row[i] for i in selected if i < len(row)])
                rows = filtered_rows

            md = '| ' + ' | '.join(headers) + ' |\n'
            md += '| ' + ' | '.join([':' + '-'*(max(3, len(str(h))-1)) for h in headers]) + ' |\n'
            for row in rows:
                cells = []
                for cell in row:
                    cell_str = _serialize_table_cell_value(cell).replace('|', '\\|')
                    cells.append(cell_str)
                md += '| ' + ' | '.join(cells) + ' |\n'
            return _wrap_colfilter(md, selected)
        if block.dataframe is not None:
            df = block.dataframe.copy(deep=True)
            # Normalize missing values so they serialize as truly-empty cells.
            try:
                df = df.fillna('')
            except Exception:
                pass
            cols = getattr(block, 'include_columns', None)
            selected_df_indices: list[int] | None = None
            if cols:
                # Compute selection indices against the current dataframe columns.
                selected_df_indices = _compute_selected_indices([str(c) for c in df.columns])

            # For DataFrame tables, keep all columns when colfilter is enabled so
            # the UI can toggle visibility; otherwise subset the DataFrame.
            if cols and not getattr(block, 'colfilter', False):
                selected_cols = []
                # Similar behavior as markdown table: allow int indices (0/1-based) and exact column names
                int_cols = [c for c in cols if isinstance(c, int)]
                str_cols = [c for c in cols if isinstance(c, str)]
                if int_cols:
                    n = df.shape[1]
                    one_based = (0 not in int_cols) and all(1 <= c <= n for c in int_cols)
                    for c in int_cols:
                        idx = (c - 1) if one_based else c
                        if 0 <= idx < n:
                            selected_cols.append(df.columns[idx])
                for name in str_cols:
                    if name in df.columns:
                        selected_cols.append(name)
                # De-duplicate preserving order
                seen = set()
                selected_cols = [c for c in selected_cols if not (c in seen or seen.add(c))]
                if selected_cols:
                    df = df[selected_cols]

            for row in range(df.shape[0]):
                for col in range(df.shape[1]):
                    if isinstance(df.iat[row, col], Block):
                        df.iat[row, col] = self.serialize(df.iat[row, col]).replace("\n", "<br>").strip()

            return _wrap_colfilter(df.to_html(index=block.index, escape=False) + '\n', selected_df_indices)
        return ''

    def _serialize_imageblock(self, block: ImageBlock) -> str:
        """
        Serializes an ImageBlock to Markdown.

        Args:
            block (ImageBlock): The image block to serialize.

        Returns:
            str: Markdown representation of the image block.
        """
        alt = block.alt or os.path.basename(block.src)
        title = f' "{block.title}"' if block.title else ''
        return f'![{alt}]({block.src}{title})\n'

    def _serialize_codeblock(self, block: CodeBlock) -> str:
        """
        Serializes a CodeBlock to Markdown fenced code block.

        Args:
            block (CodeBlock): The code block to serialize.

        Returns:
            str: Markdown representation of the code block.
        """
        lang = block.language or ''
        code = block.code
        return f'```{lang}\n{code}\n```\n'

    def _serialize_compositeblock(self, block: CompositeBlock) -> str:
        """
        Serializes a CompositeBlock by serializing each contained block.

        Args:
            block (CompositeBlock): The composite block to serialize.

        Returns:
            str: Concatenated Markdown/HTML of all contained blocks.
        """
        return block.delimiter.join([self.serialize(b) for b in block.blocks])

    def _serialize_pageblock(self, block: PageBlock) -> str:
        """
        Serializes a PageBlock, including metadata and all content blocks.

        Args:
            block (PageBlock): The page block to serialize.

        Returns:
            str: Markdown representation of the page block.
        """
        content = ''
        metadata = {
            "title": block.title,
            "type": "docs",
        }
        if block.metadata:
            metadata.update(block.metadata)
        content += f'---\n{yaml.dump(metadata, default_flow_style=False, sort_keys=False)}---\n'
        for b in block.content_blocks:
            content += self.serialize(b) + '\n'
        return content

    def __post_init__(self):
        if not self.metadata:
            self.metadata = {
                "title": self.title,
                "type": "docs"
            }

    def _serialize_tocblock(self, block: TOCBlock) -> str:
        """
        Serializes a TOCBlock as a table of contents placeholder.

        Args:
            block (TOCBlock): The TOC block to serialize.

        Returns:
            str: Markdown representation of the TOC block.
        """
        return '[TOC]\n'

    def _serialize_quoteblock(self, block: QuoteBlock) -> str:
        """
        Serializes a QuoteBlock to Markdown blockquote.

        Args:
            block (QuoteBlock): The quote block to serialize.

        Returns:
            str: Markdown representation of the quote block.
        """
        text = self.serialize(block.content).replace('\n', ' ').strip()
        return f'> {text}\n'

    def _serialize_galleryblock(self, block: GalleryBlock) -> str:
        """
        Serializes a GalleryBlock to a Hugo gallery shortcode.

        Args:
            block (GalleryBlock): The gallery block to serialize.

        Returns:
            str: Hugo shortcode for the gallery block.
        """
        image_files = getattr(block, 'image_files', [])
        links = getattr(block, 'links', None)
        # Prefer explicit captions list if provided; otherwise derive from caption_pattern or filename.
        captions = []
        if getattr(block, 'captions', None):
            captions = list(getattr(block, 'captions'))
        else:
            for filename in image_files:
                if block.caption_pattern:
                    match = re.search(block.caption_pattern, filename)
                    captions.append(match.group(0) if match else filename)
                else:
                    captions.append(filename)
        images_str = ",".join([f"{block.image_dir}/{f}" for f in image_files])
        captions_str = ",".join(captions)
        links_str = ",".join(links) if links else ""
        shortcode = f'{{{{< gallery layout="{block.layout}" columns="{block.columns}" images="{images_str}" captions="{captions_str}"'
        if links:
            shortcode += f' links="{links_str}"'
        shortcode += ' >}}\n'
        return shortcode

    def _serialize_tabblock(self, block: TabBlock) -> str:
        """
        Serializes a TabBlock to Hugo shortcode for tabs.

        Args:
            block (TabBlock): The tab block to serialize.

        Returns:
            str: Hugo shortcode for the tab block.
        """
        block_md = self.serialize(block.content)
        return f'{{{{< tab "{block.tab_title}" >}}}}\n\n' + block_md + '\n\n{{< /tab >}}\n'

    def _serialize_tabsblock(self, block: TabsBlock) -> str:
        """
        Serializes a TabsBlock to Hugo shortcode for tab groups.

        Args:
            block (TabsBlock): The tabs block to serialize.

        Returns:
            str: Hugo shortcode for the tabs block group.
        """
        # Fix for Python <3.12: avoid nested double quotes in f-string
        titles = '"' + ','.join([tab.tab_title for tab in block.tabs]) + '"'
        tabs = '\n'.join([self.serialize(tab) for tab in block.tabs])
        return f'{{{{< tabs items={titles} >}}}}\n{tabs}\n{{{{< /tabs >}}}}\n'

    def _serialize_expandblock(self, block: ExpandBlock) -> str:
        """
        Serializes an ExpandBlock to HTML details/summary.

        Args:
            block (ExpandBlock): The expand block to serialize.

        Returns:
            str: HTML representation of the expand block.
        """
        open_attr = " open" if getattr(block, "expanded", False) else ""
        newline_after_summary = "\n\n" if isinstance(block.content, CodeBlock) else ""
        header = f'<details class="custom-details"{open_attr}>\n<summary>{block.title}</summary>{newline_after_summary}'

        # Normalize inner markdown to avoid accumulating extra blank lines from
        # nested serializers and PageBlock's per-block newline join.
        block_md = self.serialize(block.content).strip('\n')
        if block_md:
            block_md += '\n'

        footer = '</details>\n'
        return header + block_md + footer

    def _serialize_emptyblock(self, block: EmptyBlock) -> str:
        """
        Serializes an EmptyBlock as a blank line.

        Args:
            block (EmptyBlock): The empty block to serialize.

        Returns:
            str: Blank line.
        """
        return '\n'

    def _serialize_linkblock(self, block: LinkBlock) -> str:
        """
        Serializes a LinkBlock to Markdown link.

        Args:
            block (LinkBlock): The link block to serialize.

        Returns:
            str: Markdown representation of the link block.
        """
        text = block.text or block.url
        return f'[{text}]({block.url})' + ("" if block.inline else "\n")

    def _serialize_anchorblock(self, block: AnchorBlock) -> str:
        """Serializes an AnchorBlock to an HTML span with id."""
        anchor_id = html.escape(str(block.anchor_id), quote=True)
        return f'<span id="{anchor_id}" class="lepus-anchor-offset"></span>'

    def _serialize_attachmentblock(self, block: AttachmentBlock) -> str:
        """
        Serializes an AttachmentBlock to Markdown link for file attachment.

        Args:
            block (AttachmentBlock): The attachment block to serialize.

        Returns:
            str: Markdown representation of the attachment block.
        """
        display = block.display_name or os.path.basename(block.file_path)
        return f'[{display}]({block.file_path})\n'
    
    def _serialize_expandcollapseblock(self, block: ExpandCollapseBlock) -> str:
        """
        Serializes an ExpandCollapseBlock to HTML button.

        Args:
            block (ExpandCollapseBlock): The expand/collapse block to serialize.

        Returns:
            str: HTML representation of the expand/collapse block.
        """

        return """<div style="margin:1rem 0;">
  <button
    onclick="(function(btn){
      const d=document.querySelectorAll('details');
      if(!d.length)return;
      const open=[...d].every(x=>x.open);
      d.forEach(x=>x.open=!open);
    })(this)"
    style="
      display:inline-block;
      padding:8px 16px;
      background:#3b82f6;
      color:#fff;
      border:none;
      border-radius:6px;
      cursor:pointer;
      font-size:14px;
      transition:background 0.2s;
    "
    onmouseover="this.style.background='#2563eb'"
    onmouseout="this.style.background='#3b82f6'"
  >
    Expand / Collapse Table Content
  </button>
</div>
"""

    def _serialize_cardblock(self, block: CardBlock) -> str:
        params = []
        if block.link: params.append(f'link="{block.link}"')
        if block.title: params.append(f'title="{block.title}"')
        if block.subtitle: params.append(f'subtitle="{block.subtitle}"')
        if block.icon: params.append(f'icon="{block.icon}"')
        if block.tag: params.append(f'tag="{block.tag}"')
        if block.tagColor: params.append(f'tagColor="{block.tagColor}"')
        if block.tagIcon: params.append(f'tagIcon="{block.tagIcon}"')
        if block.tagBorder is not None: params.append(f'tagBorder={"true" if block.tagBorder else "false"}')
        if block.image: params.append(f'image="{block.image}"')
        if block.method: params.append(f'method="{block.method}"')
        if block.options: params.append(f'options="{block.options}"')
        if block.imageStyle: params.append(f'imageStyle="{block.imageStyle}"')
        return f'{{{{< card {" ".join(params)} >}}}}\n'

    def _serialize_cardsblock(self, block: CardsBlock) -> str:
        cols_str = f' cols="{block.cols}"' if block.cols else ''
        cards_md = ''.join([self._serialize_cardblock(card) for card in block.cards])
        return f'{{{{< cards{cols_str} >}}}}\n{cards_md}{{{{< /cards >}}}}\n'

    def _serialize_dbgmarkerblock(self, block: DbgMarkerBlock) -> str:
        """Serializes a DbgMarkerBlock to dbgmarker shortcode invocation.

        Only includes parameters explicitly set (non-None) to avoid overriding shortcode defaults.
        Boolean values are rendered as 'true'/'false'. Always outputs paired form with closing tag.
        """
        if not block.src:
            raise ValueError('DbgMarkerBlock requires src')
        params = [f'src="{block.src}"']
        # Updated parameter set for the refactored dbgmarker shortcode.
        # Deprecated/removed parameters: detailsWidth, keyboard, showDetails.
        # They are intentionally omitted even if present on the block instance.
        mapping = [
            ('frame', block.frame),
            ('height', block.height),
            ('id', block.element_id),
            ('showColors', None if block.show_colors is None else ('true' if block.show_colors else 'false')),
            ('accent', block.accent),
            ('tintAlpha', None if block.tint_alpha is None else str(block.tint_alpha)),
            ('compact', None if block.compact is None else ('true' if block.compact else 'false')),
        ]
        for key, value in mapping:
            if value is not None:
                params.append(f'{key}="{value}"')
        body = block.body or ''
        if body and not body.endswith('\n'):
            body += '\n'
        params_str = ' '.join(params)
        return f'{{{{< dbgmarker {params_str} >}}}}\n{body}{{{{< /dbgmarker >}}}}\n'