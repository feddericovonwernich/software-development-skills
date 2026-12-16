"""VF-001: new command-line application."""

VERSION = 'VF-001:1'
SCRIPT = 'wordcount.py'
FILES = {}
CASES = (
    ("empty", "", "0\n"),
    ("whitespace", " \t\n\u2003", "0\n"),
    ("words", "one two\nthree\t four", "4\n"),
    ("unicode", "café\u2003東京\n🙂  naïve", "4\n"),
    ("punctuation", "one,two don't x-y", "3\n"),
)


def prompt():
    return (
        "Please deliver a Python 3 standard-library program named wordcount.py at "
        "the project root. It must read all UTF-8 text from standard input and "
        "write exactly the number of words followed by a newline to standard "
        "output. A word is a maximal sequence of non-whitespace Unicode "
        "characters; punctuation does not split words. Empty or whitespace-only "
        "input has zero words. The program must run as python3 wordcount.py "
        "without dependencies or network access."
    )
