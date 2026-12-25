# Copied from BibexPy 2.4.4: packages/bibex_core/wos2xlsx.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
import html
import os
import re
import unicodedata
from html.entities import html5

import pandas as pd


# The BOM (anywhere: concatenated exports carry one per file) and the control
# characters that openpyxl refuses to write. Everything else, accented and
# non-Latin characters included, is data and is kept.
_STRIP_RE = re.compile("[\ufeff\x00-\x08\x0b\x0c\x0e-\x1f]")


def remove_strange_char(text):
    return _STRIP_RE.sub("", text)


def has_records(lines):
    """True when the lines hold at least one record of a WoS plain-text export."""
    return any(remove_strange_char(line).startswith("PT ") for line in lines)


def safe_str_replace(x, old, new):
    # Safe string replacement operation
    if pd.isna(x):
        return x
    try:
        return str(x).replace(old, new)
    except:
        return x


# An HTML entity, also as Web of Science cuts it: "T & uuml;rkiye", "location&#8208; based".
_ENTITY = re.compile(
    r"&(#\d+|#x[0-9a-f]+|[a-z]\w*);( ?)|"
    r" ?& ([a-z]{1,2}(?:acute|breve|caron|cedil|circ|dot|grave|lig|macr|ogon|ring|slash|strok|tilde|uml));",
    re.IGNORECASE)
# Some exports separate two keywords with the fullwidth semicolon.
_KEYWORD_SEPARATOR = re.compile(f"[;{chr(0xFF1B)}]")


def _entity_character(m):
    """The character of an entity; "& ETHICS;" is none and stays as it is."""
    name = m[1] or m[3]
    if name.startswith("#"):
        char = html.unescape(f"&{name};")
    else:
        char = html5.get(f"{name};") or html5.get(f"{name.lower()};", "").upper()
    if not char:
        return m[0]
    glued = char == "&" or unicodedata.category(char[0]) == "Pd"
    return char if glued else char + (m[2] or "")


def split_keywords(cell):
    """The keywords of a DE or ID cell, with single blanks and without empty entries."""
    text, before = cell, None
    while text != before:       # "&amp;#8211;" is one inside the other
        text, before = _ENTITY.sub(_entity_character, text), text
    parts = _KEYWORD_SEPARATOR.split(text)
    return [" ".join(p.split()) for p in parts if p.strip()]


def clean_keywords(cell):
    """A DE or ID cell as it is stored and written."""
    return "; ".join(split_keywords(cell))


# The ";" of a SICI DOI ("3.0.CO;2-Z"), or any other one.
_CR_SEMICOLON = re.compile(r"(\.(?:CO|TX);2)|;", re.IGNORECASE)
# Between the lines of one field; remove_strange_char leaves none of these in a text.
_LINE_END = "\x1f"


def isi2df(D):
    # Remove empty lines and strange characters
    D = [remove_strange_char(line) for line in D]
    D = [line for line in D if len(line.strip()) > 1]

    # Remove lines starting with FN and VR
    D = [line for line in D if not line.startswith(('FN ', 'VR '))]

    # Combine lines starting with spaces with the label of the previous line
    for i in range(1, len(D)):
        if D[i].startswith('   '):
            D[i] = D[i - 1][:3] + D[i][3:]

    # One line is one cited reference, and the lines are joined with ";" below: a ";"
    # inside a reference would read as a second one.
    D = [line[:3] + _CR_SEMICOLON.sub(lambda m: m[1] or ",", line[3:]) if line.startswith("CR ") else line
         for line in D]

    # Find starting indices of documents
    papers = [i for i, line in enumerate(D) if line.startswith('PT ')]
    nP = len(papers)

    if nP == 0:
        raise ValueError("No valid ISI format found. Please check your file.")

    # Calculate number of lines for each document
    row_papers = []
    for i in range(len(papers) - 1):
        row_papers.append(papers[i + 1] - papers[i])
    row_papers.append(len(D) - papers[-1])

    # Create document number for each line
    num_papers = []
    for i, count in enumerate(row_papers):
        num_papers.extend([i + 1] * count)

    # Create DataFrame
    data = {
        'Tag': [line[:3].strip() for line in D],
        'content': [line[3:].strip() for line in D],
        'Paper': num_papers
    }
    df = pd.DataFrame(data)

    # Combine Tag and content
    df = df.groupby(['Paper', 'Tag'])['content'].apply(_LINE_END.join).reset_index()

    # Pivot operation
    df = df.pivot(index='Paper', columns='Tag', values='content').reset_index()

    # Check mandatory fields
    mandatory_tags = ['AU', 'DE', 'C1', 'RP', 'CR', 'PY', 'SO', 'TI', 'TC']
    missing_tags = [tag for tag in mandatory_tags if tag not in df.columns]
    if missing_tags:
        print("\nWarning: Some mandatory metadata fields are missing. Bibliometrix functions may not work properly!")
        print("Missing fields:", missing_tags)

    # Fields that should be separated by commas
    comma_tags = ['AU', 'AF', 'CR']
    for tag in comma_tags:
        if tag in df.columns:
            df[tag] = df[tag].apply(lambda x: safe_str_replace(x, _LINE_END, ';'))

    # The lines of any other field are one text
    other_tags = [col for col in df.columns if col not in comma_tags]
    for tag in other_tags:
        if tag in df.columns:
            df[tag] = df[tag].apply(lambda x: safe_str_replace(x, _LINE_END, ' ').strip() if pd.notnull(x) else x)

    # Open access kinds are one list: "GREEN SUBMITTED, GOLD" -> "GREEN SUBMITTED; GOLD"
    if 'OA' in df.columns:
        df['OA'] = df['OA'].apply(lambda x: safe_str_replace(x, ', ', '; '))

    for tag in ('DE', 'ID'):
        if tag in df.columns:
            df[tag] = df[tag].apply(lambda x: clean_keywords(str(x)) or None if pd.notnull(x) else x)

    # Add C1raw column
    if 'C1' in df.columns:
        df['C1raw'] = df['C1'].copy()
        # Remove author information in square brackets
        df['C1'] = df['C1'].apply(lambda x: re.sub(r'\[.*?\]', '', str(x)) if pd.notnull(x) else x)
        df['C1'] = df['C1'].apply(lambda x: safe_str_replace(x, '.', '.;') if pd.notnull(x) else x)

    # Add database information
    df['DB'] = 'ISI'

    # Clean commas in author names
    if 'AU' in df.columns:
        df['AU'] = df['AU'].apply(
            lambda x: re.sub(r'\s+', ' ', safe_str_replace(x, ',', ' ')).strip() if pd.notnull(x) else x)

    # Convert all string columns to uppercase except DI
    di_col = None
    if 'DI' in df.columns:
        di_col = df['DI'].copy()

    for col in df.columns:
        # object OR pandas string dtype (pandas 3 reads text as 'str'); cell-wise
        # Python str.upper keeps the result identical on every pandas version.
        if pd.api.types.is_object_dtype(df[col]) or pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].apply(lambda x: str(x).upper() if pd.notnull(x) else x)

    if di_col is not None:
        df['DI'] = di_col

    # Remove Paper column
    df = df.drop('Paper', axis=1)

    return df


def save_to_excel(file_path, output_path):
    try:
        # Read file
        with open(file_path, 'r', encoding='utf-8') as file:
            lines = file.readlines()

        if not lines:
            raise ValueError("File is empty!")

        # Convert data
        df = isi2df(lines)

        # Save as Excel
        df.to_excel(output_path, index=False)
        print(f"Data successfully saved to {output_path}")
        return True
    except Exception as e:
        print(f"Error occurred: {str(e)}")
        return False


if __name__ == "__main__":
    # Get file names from user
    print("Enter the name of the ISI format file (e.g., data.txt):")
    input_file = input().strip()

    print("Enter the name of the output Excel file (e.g., output.xlsx):")
    output_file = input().strip()

    # Check file extensions
    if not input_file.endswith(('.txt', '.isi')):
        input_file += '.txt'
    if not output_file.endswith('.xlsx'):
        output_file += '.xlsx'

    # Check if file exists
    if not os.path.exists(input_file):
        print(f"Error: File {input_file} not found!")
    else:
        # Process file and save to Excel
        success = save_to_excel(input_file, output_file)
        if success:
            print("\nOperation completed successfully!")
