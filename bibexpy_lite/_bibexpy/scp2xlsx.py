# Copied from BibexPy 2.4.4: packages/bibex_core/scp2xlsx.py
# Do not edit: change BibexPy, then run tools/sync_from_bibexpy.py.
import pandas as pd
import re
import os
from typing import List, Optional, Union

from .wos2xlsx import clean_keywords, remove_strange_char


def _is_text_dtype(s: pd.Series) -> bool:
    """True for object columns and pandas string columns (pandas 2 and 3)."""
    return pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)


def _upper_str_cell(x):
    """Python str.upper on string cells only; anything else is returned as is."""
    return x.upper() if isinstance(x, str) else x


def abbrev_title(title: str) -> str:
    # This function can be used to abbreviate journal names
    # Simple version for now
    return title.replace('.', '').upper()


def labelling(data: pd.DataFrame) -> pd.DataFrame:
    """Converts column labels to standard format"""

    df_tag = pd.DataFrame([
        ["Abbreviated Source Title", "JI"],
        ["Affiliations", "C1"],
        ["Authors", "AU"],
        ["Author Names", "AU"],
        ["Author full names", "AF"],
        ["Source title", "SO"],
        ["Titles", "TI"],
        ["Title", "TI"],
        ["Publication Year", "PY"],
        ["Year", "PY"],
        ["Volume", "VL"],
        ["Issue", "IS"],
        ["Page count", "PP"],
        ["Page start", "BP"],
        ["Page end", "EP"],
        ["Art. No.", "AR"],
        ["ISSN", "SN"],
        ["PubMed ID", "PM"],
        ["Cited by", "TC"],
        ["DOI", "DI"],
        ["Link", "URL"],
        ["Abstract", "AB"],
        ["Author Keywords", "DE"],
        ["Indexed Keywords", "ID"],
        ["Index Keywords", "ID"],
        ["Funding Details", "FU"],
        ["Funding Texts", "FX"],
        ["Funding Text 1", "FX"],
        ["References", "CR"],
        ["Correspondence Address", "RP"],
        ["Publisher", "PU"],
        ["Open Access", "OA"],
        ["Language of Original Document", "LA"],
        ["Document Type", "DT"],
        ["Source", "DB"],
        ["EID", "UT"]
    ], columns=['orig', 'tag'])

    # Get the current column names
    label = pd.DataFrame({'orig': data.columns})

    # Perform the matching
    label = label.merge(df_tag, on='orig', how='left')

    # Use the original name for unmatched columns
    label['tag'] = label['tag'].fillna(label['orig'])

    # Update the column names
    data.columns = label['tag']

    return data


# Scopus author id appended to a full name: "DOE, JANE (57200000000)". At least
# five digits, so that a numbered name such as "(2)" is left alone.
_AUTHOR_ID_RE = r"\s*\(\d{5,}\)(?=\s*(?:;|$))"


def format_issn(value: str) -> str:
    """Write every 8-character ISSN of a cell as NNNN-NNNN, joined with "; "."""
    out = []
    for part in str(value).split(";"):
        part = part.strip()
        if not part:
            continue
        compact = re.sub(r"[\s-]", "", part).upper()
        if re.fullmatch(r"\d{7}[\dX]", compact):
            part = f"{compact[:4]}-{compact[4:]}"
        out.append(part)
    return "; ".join(out)


def _clean_cell(x):
    """A text cell without the characters a workbook refuses; anything else as is."""
    return remove_strange_char(x) if isinstance(x, str) else x


# A name suffix behind a comma ("Marchetti MJ, Jr"): part of the name before it.
_SUFFIX_RE = re.compile(r",\s*(JR|SR|II|III|IV)(?=\s*(?:[,;]|$))", re.IGNORECASE)
# The hyphen between two single-letter initials ("K.-H."); WoS writes "KH".
_INITIAL_HYPHEN_RE = re.compile(r"(?<=\b\w)\.?-(?=\w\b)")


def _clean_authors(cell: str) -> str:
    """The Scopus author list as WoS conversions write AU: "PARK KH; MARCHETTI MJ JR"."""
    cell = _INITIAL_HYPHEN_RE.sub("", cell).replace(".", "")
    cell = _SUFFIX_RE.sub(r" \1", cell)
    # Older exports separate the authors by commas and have no ";".
    return _single_blanks(cell.replace(",", "" if ";" in cell else ";"))


# Scopus open access words as WoS writes them; "All Open Access" says nothing more.
_OA_WORDS = {
    "ALL OPEN ACCESS": "", "GOLD OPEN ACCESS": "GOLD", "HYBRID GOLD OPEN ACCESS": "HYBRID",
    "BRONZE OPEN ACCESS": "BRONZE", "GREEN OPEN ACCESS": "GREEN",
}


def _open_access(cell: str) -> str:
    parts = (p.strip() for p in cell.split(";"))
    return "; ".join(w for w in (_OA_WORDS.get(p.upper(), p) for p in parts) if w)


def _single_blanks(cell: str) -> str:
    return " ".join(cell.split())


def _to_field_tags(df: pd.DataFrame) -> pd.DataFrame:
    """One file's columns under their field tags, with the journal abbreviations.

    Files may name a field differently, so this runs per file, before they are
    joined. Two columns of one file with the same tag become one, the first filled
    value winning.
    """
    df = labelling(df)
    if df.columns.duplicated().any():
        columns = {}
        for i, tag in enumerate(df.columns):
            values = df.iloc[:, i]
            columns[tag] = columns[tag].where(columns[tag] != '', values) if tag in columns else values
        df = pd.DataFrame(columns, index=df.index)

    # A stray blank would keep one journal or title as two values
    for tag in ('SO', 'JI', 'J9', 'PU', 'TI'):
        if tag in df.columns:
            df[tag] = df[tag].map(_single_blanks)
    for tag in ('DE', 'ID'):
        if tag in df.columns:
            df[tag] = df[tag].map(clean_keywords)

    if 'JI' in df.columns:
        df['J9'] = df['JI'].str.replace('.', '', regex=False).map(_single_blanks)
    elif 'SO' in df.columns:
        df['J9'] = df['SO'].apply(abbrev_title)
        df['JI'] = df['J9']
    return df


def _file_problem(df: pd.DataFrame) -> str:
    """Why a parsed CSV file contributes nothing; "" when it is a usable Scopus export."""
    columns = {str(c).strip() for c in df.columns}
    if not ({"Title", "Titles"} & columns and {"Authors", "Author Names", "EID", "DOI"} & columns):
        return "not a Scopus CSV export: the Title and Authors/EID columns are missing"
    if df.empty:
        return "empty file: no records"
    return ""


def csvScopus2df(files: Union[str, List[str]], problems: Optional[list] = None) -> pd.DataFrame:
    """
    Reads and processes Scopus CSV files

    Parameters:
    -----------
    files : str or list of str
        Path to CSV files to process
    problems : list, optional
        Receives one (file, reason) pair for every file that was skipped

    Returns:
    --------
    pd.DataFrame
        Processed data frame
    """

    if isinstance(files, str):
        files = [files]

    all_data = []
    skipped: list = [] if problems is None else problems

    for file in files:
        try:
            # Read CSV file
            df = pd.read_csv(file,
                             dtype=str,  # Read all columns as string
                             na_values='',  # Mark empty values as NA
                             keep_default_na=False,  # Don't use default NA values
                             encoding='utf-8')  # Use UTF-8 encoding

            # Replace NA values with empty string
            df = df.fillna('')
            for i in range(df.shape[1]):
                df.isetitem(i, df.iloc[:, i].map(_clean_cell))

            reason = _file_problem(df)
            if reason:
                print(f"Error: Skipped file {file}: {reason}")
                skipped.append((file, reason))
                continue

            all_data.append(_to_field_tags(df))

        except pd.errors.EmptyDataError:
            print(f"Error: Skipped file {file}: empty file")
            skipped.append((file, "empty file: no records"))
        except Exception as e:
            print(f"Error: Failed to read file {file}: {str(e)}")
            skipped.append((file, f"cannot be read: {e}"))

    if not all_data:
        raise ValueError("No files could be read! " + "; ".join(f"{f}: {r}" for f, r in skipped))

    # Merge all dataframes: every column of every file, the first file's order first
    DATA = pd.concat(all_data, ignore_index=True).fillna('')

    # Clean author names
    if 'AU' in DATA.columns:
        # Cell by cell: the lookarounds are beyond the Arrow string kernels
        DATA['AU'] = DATA['AU'].map(_clean_authors)

    if 'OA' in DATA.columns:
        DATA['OA'] = DATA['OA'].map(_open_access)

    # The ids stay available in 'Author(s) ID'; AF holds names only
    if 'AF' in DATA.columns:
        # Cell by cell: the lookahead is beyond the Arrow string kernels
        DATA['AF'] = DATA['AF'].map(lambda x: _single_blanks(re.sub(_AUTHOR_ID_RE, '', x)))

    if 'SN' in DATA.columns:
        DATA['SN'] = DATA['SN'].map(format_issn, na_action='ignore')

    # Store raw institution information
    if 'C1' not in DATA.columns:
        DATA['C1'] = ''

    # Store DI and URL values (before converting to uppercase)
    di_values = DATA.get('DI', None)
    url_values = DATA.get('URL', None)

    # Convert all string columns to uppercase
    # Gate on object OR pandas string dtype (pandas 3 reads text as 'str', so a
    # plain dtype == 'object' test would skip every column), and upper-case with
    # Python's str.upper so "ß" -> "SS" on every pandas version (the Arrow
    # kernel behind the 'str' dtype would produce "ẞ"). Non-string cells and
    # missing cells are left unchanged.
    for col in DATA.columns:
        if _is_text_dtype(DATA[col]):
            DATA[col] = DATA[col].map(_upper_str_cell)

    # Restore DI and URL values
    if di_values is not None:
        DATA['DI'] = di_values
    if url_values is not None:
        DATA['URL'] = url_values

    return DATA


def save_to_excel(file_paths: Union[str, List[str]], output_path: str) -> bool:
    """
    Processes Scopus CSV files and saves as Excel file

    Parameters:
    -----------
    file_paths : str or list of str
        Path to CSV files to process
    output_path : str
        Path to output Excel file

    Returns:
    --------
    bool
        Whether the operation was successful
    """
    try:
        # Convert data
        df = csvScopus2df(file_paths)

        # Save as Excel
        df.to_excel(output_path, index=False)
        print(f"Data successfully saved to {output_path}")
        return True
    except Exception as e:
        print(f"Error occurred: {str(e)}")
        return False


if __name__ == "__main__":
    try:
        # Show current working directory
        print(f"Current working directory: {os.getcwd()}")

        while True:
            # Get file names from user
            print("\nEnter the full path or file names of Scopus CSV files separated by commas")
            print("Example 1: data1.csv,data2.csv")
            print("Example 2: C:/Users/data1.csv,D:/Data/data2.csv")
            print("(Type 'q' to quit)")

            input_str = input().strip()
            if input_str.lower() == 'q':
                print("Program terminating...")
                break

            input_files = [f.strip() for f in input_str.split(',')]

            # Get output file name
            print("\nEnter the name or full path of the output Excel file")
            print("Example 1: output.xlsx")
            print("Example 2: C:/Users/output.xlsx")
            output_file = input().strip()

            # Check file extensions
            input_files = [f if f.endswith('.csv') else f + '.csv' for f in input_files]
            if not output_file.endswith('.xlsx'):
                output_file += '.xlsx'

            # Check if files exist
            missing_files = [f for f in input_files if not os.path.exists(f)]
            if missing_files:
                print("\nError: The following files were not found:")
                for f in missing_files:
                    print(f"- {f}")
                print("\nPlease check the file names and try again.")
                continue

            # Process files and save to Excel
            print("\nProcessing files...")
            success = save_to_excel(input_files, output_file)
            if success:
                print("\nOperation completed successfully!")
                print(f"Result file: {os.path.abspath(output_file)}")

            # Ask if user wants to continue
            print("\nDo you want to process more files? (Y/N)")
            if input().strip().upper() != 'Y':
                print("Program terminating...")
                break

    except Exception as e:
        print(f"\nAn unexpected error occurred: {str(e)}")
