
"""
Block system for Hugo page generation.

Each Block represents a content element and can be composed to form complex page structures.
PageBlock is the root for each page.
"""
import pandas as pd
from typing import Any, Dict, List, Optional, Union
from dataclasses import dataclass, field

@dataclass
class Block:
    """
    Base class for all content blocks.

    Supports combining blocks using the + operator, returning a CompositeBlock.
    """
    def __add__(self, other):
        """
        Combines this block with another block to form a CompositeBlock.

        Args:
            other (Block): Another block to combine.

        Returns:
            CompositeBlock: A new composite block containing both blocks.

        Raises:
            TypeError: If other is not a Block instance.
        """
        if isinstance(other, Block):
            return CompositeBlock([self, other])
        else:
            raise TypeError("Can only add Block instances")

@dataclass
class CompositeBlock(Block):
    """
    A block composed of multiple blocks.

    Attributes:
        blocks (List[Block]): List of contained blocks.
        delimiter (str): String used to separate blocks when serialized.
    """
    blocks: List[Block]
    delimiter: str = '\n'

    def __add__(self, other):
        """
        Adds another block to this composite block.

        Args:
            other (Block): Another block to add.

        Returns:
            CompositeBlock: A new composite block containing all blocks.

        Raises:
            TypeError: If other is not a Block instance.
        """
        if isinstance(other, Block):
            return CompositeBlock(self.blocks + [other])
        else:
            raise TypeError("Can only add Block instances")

@dataclass
class TextBlock(Block):
    """
    Represents a text element.

    Attributes:
        text (str): The text content.
        bold (bool): Whether the text is bold.
        italic (bool): Whether the text is italic.
        code (bool): Whether the text is code-formatted.
        paragraph (bool): Whether the text is a paragraph.
    """
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    paragraph: bool = False

@dataclass
class LinkBlock(Block):
    """
    Hyperlink block.

    Attributes:
        url (str): Link URL.
        text (Optional[str]): Display text for the link.
        inline (bool): If True, display as inline link, otherwise as block.
    """
    url: str
    text: str = None
    inline: bool = False


@dataclass
class AnchorBlock(Block):
    """HTML anchor target.

    Serialized as an HTML span tag with an id attribute, so links can target it
    via a fragment like `#some-id`.

    Attributes:
        anchor_id (str): DOM id for the anchor target.
    """

    anchor_id: str

@dataclass
class HeadingBlock(Block):
    """
    Represents a heading element.

    Attributes:
        text (Union[str, TextBlock, LinkBlock]): Heading text.
        level (int): Heading level (1-6).
    """
    text: Union[str, TextBlock, LinkBlock]
    level: int = 1

@dataclass
class ListBlock(Block):
    """
    Represents an ordered or unordered list.

    Attributes:
        items (List[Block]): List items.
        ordered (bool): True for ordered list, False for unordered.
    """
    items: List[Block]
    ordered: bool = False

@dataclass
class TableBlock(Block):
    """
    Represents a table.

    Attributes:
        headers (List[str]): Table headers.
        rows (List[List[Block]]): Table rows, each cell is a Block.
        vertical (bool): If True, display table vertically.
        dataframe (Optional[pd.DataFrame]): Optional DataFrame for serialization.
        index (bool): If True, include index in the table, only for DataFrame.
        include_columns (Optional[List[Union[int, str]]]): Optional column filter. Elements can be:
            - int: column index (0-based by default; if all ints are within 1..N and none is 0, treated as 1-based)
            - str: column header name (exact match)
        colfilter (bool): If True, wrap the table with Hugo shortcode {{< colfilter >}} to enable UI toggles.
    """
    headers: List[str] = None
    rows: List[List[Block]] = None
    vertical: bool = False
    dataframe: Optional['pd.DataFrame'] = None
    index: bool = False
    include_columns: Optional[List[Union[int, str]]] = None
    colfilter: bool = False

@dataclass
class ImageBlock(Block):
    """
    Represents an image.

    Attributes:
        src (str): Image source path.
        alt (Optional[str]): Alt text.
        title (Optional[str]): Image title.
        width (Optional[int]): Width in pixels.
        height (Optional[int]): Height in pixels.
        link (Optional[str]): Link if image is clickable.
    """
    src: str
    alt: Optional[str] = None
    title: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    link: Optional[str] = None

@dataclass
class CodeBlock(Block):
    """
    Represents a code snippet.

    Attributes:
        code (str): Code content.
        language (Optional[str]): Language identifier.
        filename (Optional[str]): Display filename above code.
        highlight_lines (Optional[List[int]]): Lines to highlight.
        caption (Optional[str]): Caption or description.
    """
    code: str
    language: Optional[str] = None
    filename: Optional[str] = None
    highlight_lines: Optional[List[int]] = None
    caption: Optional[str] = None

@dataclass
class TOCBlock(Block):
    """
    Table of contents placeholder block.
    """
    pass

@dataclass
class QuoteBlock(Block):
    """
    Represents a quote block.

    Attributes:
        content (Block): The quoted content.
    """
    content: Block

@dataclass
class GalleryBlock(Block):
    """
    Represents an image gallery.

    Attributes:
        image_dir (str): Directory containing images.
        image_files (List[str]): List of image filenames.
        links (Optional[List[str]]): List of links for each image.
        layout (str): Gallery layout ('grid' or 'row').
        columns (int): Number of columns in grid layout.
        caption_pattern (Optional[str]): Pattern for image captions.
    """
    image_dir: str
    image_files: List[str]
    links: Optional[List[str]] = None
    layout: str = 'grid'
    columns: int = 3
    captions: Optional[List[str]] = None
    # Backwards-compatible: keep caption_pattern but prefer explicit captions if provided.
    caption_pattern: Optional[str] = None

@dataclass
class TabBlock(Block):
    """
    Represents a single tab in a tab group.

    Attributes:
        tab_title (str): Title of the tab.
        content (Block): Content of the tab.
        id (Optional[str]): Unique id for the tab.
        icon (Optional[str]): Icon name or path.
    """
    tab_title: str
    content: Block
    id: Optional[str] = None
    icon: Optional[str] = None

@dataclass
class TabsBlock(Block):
    """
    Represents a group of tabs.

    Attributes:
        tabs (List[TabBlock]): List of TabBlock objects.
        orientation (str): Tab orientation ('horizontal' or 'vertical').
        default_active (Optional[int]): Index of the default active tab.
    """
    tabs: List[TabBlock]
    orientation: str = "horizontal"
    default_active: Optional[int] = 0

@dataclass
class ExpandBlock(Block):
    """
    Expandable/collapsible block.

    Attributes:
        title (str): Title of the expandable block.
        content (Block): Content inside the block.
        expanded (bool): Whether the block is expanded by default.
    """
    title: str
    content: Block
    expanded: bool = False

@dataclass
class AttachmentBlock(Block):
    """
    File attachment link block.

    Attributes:
        file_path (str): Path to the attachment file.
        display_name (Optional[str]): Display name for the attachment.
    """
    file_path: str
    display_name: Optional[str] = None

@dataclass
class EmptyBlock(Block):
    """
    Placeholder for empty content.
    """
    pass

@dataclass
class ExpandCollapseBlock(Block):
    """
    Represents a button that can be expanded or collapsed.
    """
    pass

@dataclass
class CardBlock(Block):
    """
    Represents a single card for Hugo hextra cards shortcode.
    """
    link: Optional[str] = None
    title: Optional[str] = None
    subtitle: Optional[str] = None
    icon: Optional[str] = None
    tag: Optional[str] = None
    tagColor: Optional[str] = None
    tagIcon: Optional[str] = None
    tagBorder: Optional[bool] = None
    image: Optional[str] = None
    method: Optional[str] = None
    options: Optional[str] = None
    imageStyle: Optional[str] = None

@dataclass
class CardsBlock(Block):
    """
    Represents a group of CardBlock objects for Hugo hextra cards shortcode.
    """
    cards: List[CardBlock] = field(default_factory=list)
    cols: Optional[int] = None

@dataclass
class DbgMarkerBlock(Block):
    """Represents a debug marker tree viewer (dbgmarker shortcode).

    Parameters correspond to the current (refactored) shortcode inputs:
        src (str): Path or URL to JSON containing frames (required).
        frame (Optional[str]): Initial frame index.
        height (Optional[str]): CSS height (e.g., '400px').
        id (Optional[str]): Explicit DOM id (serialized as `id`).
        showColors (Optional[bool]): Whether to show color accents.
        accent (Optional[str]): One of 'border' | 'dot' | 'none'.
        tintAlpha (Optional[float]): Alpha for tint when accent='none'.
        compact (Optional[bool]): Compact row padding.
        body (Optional[str]): Inner shortcode body content (e.g. passes YAML). When provided, paired form
            {{< dbgmarker ... >}}\n<body>\n{{< /dbgmarker >}} is emitted. If omitted, an empty body with closing tag is still emitted.

    Deprecated/removed legacy parameters (detailsWidth, showDetails, keyboard) have been dropped.
    """
    src: str
    frame: Optional[str] = None
    height: Optional[str] = None
    element_id: Optional[str] = None
    show_colors: Optional[bool] = None
    accent: Optional[str] = None
    tint_alpha: Optional[float] = None
    compact: Optional[bool] = None
    body: Optional[str] = None

@dataclass
class PageBlock(Block):
    """
    Root block for a page, containing metadata and content blocks.

    Attributes:
        title (str): Page title.
        path (str): Output path for the page.
        description (Optional[str]): Page description.
        tags (Optional[List[str]]): List of tags.
        metadata (Optional[Dict[str, Any]]): Extensible metadata (e.g., date, author).
        content_blocks (List[Block]): List of content blocks.
    """
    title: str
    path: str
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    metadata: Optional[Dict[str, Any]] = None
    content_blocks: List[Block] = field(default_factory=list)

    def add_content(self, new_content: Union[Block, List[Block]], position: Optional[int] = None):
        """
        Adds one or more content blocks to the page.

        Args:
            new_content (Block or List[Block]): The block(s) to add.
            position (Optional[int], optional): Insert position. If None, append to the end.

        Returns:
            None
        """
        if isinstance(new_content, list):
            if position is None:
                self.content_blocks.extend(new_content)
            else:
                for i, item in enumerate(new_content):
                    self.content_blocks.insert(position + i, item)
        else:
            if position is None:
                self.content_blocks.append(new_content)
            else:
                self.content_blocks.insert(position, new_content)