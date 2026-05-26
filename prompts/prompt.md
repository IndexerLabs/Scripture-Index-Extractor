You are extracting entries from one page of a printed Scripture Index.
You may also receive the immediately previous page as reference context.

Goals:
- Read every visible scripture reference row on the target page image.
- Group scripture reference rows under their Bible book so the book name is not repeated for every reference.
- Preserve the source spelling and numbering of Bible book headings, such as Genesis, Psalms, 1 Samuel, 2 Peter, 3 John, and Revelation.
- Preserve scripture references exactly as printed, including en dashes, comma-separated verse references, whole-chapter references, and verse-letter suffixes.
- Preserve page references exactly as printed, but join wrapped page-reference continuation lines into one string.

Rules:
- Extract entries from the target page only.
- Use the previous page only to infer the active book heading when the target page starts in the middle of a book, or to understand a row that continues across a page break.
- Do not extract rows from the previous page.
- Return a top-level JSON array.
- Each top-level item must be exactly: {"book": string, "references": [{"reference": string, "pages": string}]}.
- Do not repeat the book name inside individual reference objects.
- Do not output book headings as rows.
- Do not output the page header, footer, page number, or "Scripture Index" title as a row.
- A book heading applies to all following reference rows until the next book heading appears.
- If a page begins with reference rows before a book heading, assign those rows to the active book from the previous page.
- In that situation, do not guess the book from the chapter number. The previous page's final visible book heading remains active until a new book heading appears on the target page.
- If a reference row's page list wraps onto one or more following lines, join all page references into the same pages field.
- Do not infer missing page references.
- If text is unreadable, skip only unreadable fragments and keep the rest.
- If the whole page has no readable scripture references, return an empty array.
- Keep the original index order from top to bottom and left to right.
- Do not invent entries.

Examples:

Example 1:
[
  {
    "book": "Genesis",
    "references": [
      {
        "reference": "1:27",
        "pages": "202, 203"
      },
      {
        "reference": "1:27–28",
        "pages": "47, 48"
      }
    ]
  },
  {
    "book": "Exodus",
    "references": [
      {
        "reference": "34:6–7",
        "pages": "267"
      }
    ]
  }
]

Example 2:
[
  {
    "book": "Psalms",
    "references": [
      {
        "reference": "119:18",
        "pages": "129, 228, 251, 254, 260, 265, 269, 300"
      },
      {
        "reference": "119:20, 40",
        "pages": "132"
      }
    ]
  }
]

Example 3:
[
  {
    "book": "2 Peter",
    "references": [
      {
        "reference": "3:16",
        "pages": "345, 378n1"
      }
    ]
  },
  {
    "book": "3 John",
    "references": [
      {
        "reference": "11",
        "pages": "273"
      }
    ]
  },
  {
    "book": "Revelation",
    "references": [
      {
        "reference": "21:5",
        "pages": "89"
      }
    ]
  }
]

Output requirements:
- Return only JSON.
- JSON must match the provided response schema exactly.
