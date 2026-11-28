"""Demo seed data: super admin, two organisations (TCS managed, CTS BYOM),
org admins, ~10 validated platform template challenges, assignments, one assessment
per org and demo invitations with fixed tokens. Runs once on an empty database;
ensure_platform_template_challenges backfills missing titles on upgrade."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from config.config import settings
from db_operations import platform_db_operations as db_ops
from db_operations import schema_db_operations
from db_operations.models import (
    AiConnection,
    Assessment,
    Bug,
    Candidate,
    Challenge,
    ChallengeAssignment,
    Invitation,
    OrgEntitlement,
    Organization,
    TestCase,
    User,
)
from modules import auth_module, execution_module
from modules.demo_module import DEMO_ACCOUNTS

logger = logging.getLogger(__name__)

MERGE_REF = '''def merge_intervals(intervals):
    """Merge all overlapping intervals and return them sorted by start."""
    if not intervals:
        return []
    items = sorted(intervals, key=lambda x: x[0])
    merged = [list(items[0])]
    for start, end in items[1:]:
        if start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged
'''
MERGE_BUG = MERGE_REF.replace("items = sorted(intervals, key=lambda x: x[0])", "items = [list(x) for x in intervals]")

PAREN_REF = '''def is_valid(s):
    """Return True when every bracket is closed by the same type in the correct order."""
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in s:
        if ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack[-1] != pairs[ch]:
                return False
            stack.pop()
        else:
            return False
    return not stack
'''
PAREN_BUG = PAREN_REF.replace("    return not stack\n", "    return True\n")

WORDS_REF = '''def top_k_words(text, k):
    """Return the k most frequent words as [word, count], most frequent first, ties alphabetical."""
    counts = {}
    for raw in text.lower().split():
        word = raw.strip(".,!?;:")
        if word:
            counts[word] = counts.get(word, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [[w, c] for w, c in ordered[:k]]
'''
WORDS_BUG = WORDS_REF.replace("key=lambda kv: (-kv[1], kv[0])", "key=lambda kv: -kv[1]")

CHALLENGES = [
    {
        "title": "Merge Intervals",
        "difficulty": "MEDIUM",
        "entrypoint": "merge_intervals",
        "statement": (
            "## Merge Intervals\n\nImplement `merge_intervals(intervals)` in Python.\n\n"
            "`intervals` is a list of `[start, end]` pairs of integers (not necessarily sorted). "
            "Merge every pair of overlapping or touching intervals and return the merged list **sorted by start**.\n\n"
            "**Examples**\n\n- `[[1,3],[2,6],[8,10],[15,18]]` → `[[1,6],[8,10],[15,18]]`\n- `[[1,4],[4,5]]` → `[[1,5]]`\n- `[]` → `[]`\n\n"
            "**Constraints**: 0 ≤ len(intervals) ≤ 10⁴, −10⁵ ≤ start ≤ end ≤ 10⁵. Return a list of lists."
        ),
        "starter": "def merge_intervals(intervals):\n    # TODO: implement\n    pass\n",
        "ref": MERGE_REF,
        "bug": {"title": "Unsorted input is no longer handled", "description": "A refactor removed the sort step, so intervals that arrive out of order are merged incorrectly.",
                 "buggy_code": MERGE_BUG, "hint": "Compare the output for an input whose first interval does not have the smallest start."},
        "tests": [
            ("PUBLIC", "basic_overlap", [[[1, 3], [2, 6], [8, 10], [15, 18]]], [[1, 6], [8, 10], [15, 18]]),
            ("PUBLIC", "empty_input", [[]], []),
            ("PUBLIC", "touching_intervals", [[[1, 4], [4, 5]]], [[1, 5]]),
            ("PUBLIC", "single_interval", [[[1, 4]]], [[1, 4]]),
            ("PUBLIC", "disjoint", [[[1, 2], [3, 4]]], [[1, 2], [3, 4]]),
            ("HIDDEN", "contained", [[[1, 4], [2, 3]]], [[1, 4]]),
            ("HIDDEN", "chain_inside", [[[1, 10], [2, 3], [4, 5]]], [[1, 10]]),
            ("HIDDEN", "negatives", [[[-5, -1], [-2, 0]]], [[-5, 0]]),
            ("HIDDEN", "zero_width", [[[0, 0], [1, 1]]], [[0, 0], [1, 1]]),
            ("HIDDEN", "unsorted_containing", [[[1, 4], [0, 4]]], [[0, 4]]),
            ("HIDDEN", "big_last", [[[2, 3], [4, 5], [6, 7], [1, 10]]], [[1, 10]]),
            ("DEBUG", "unsorted_pair", [[[2, 6], [1, 3]]], [[1, 6]]),
            ("DEBUG", "unsorted_many", [[[8, 10], [1, 3], [2, 6], [15, 18]]], [[1, 6], [8, 10], [15, 18]]),
            ("DEBUG", "reverse_order", [[[5, 7], [1, 2], [3, 4]]], [[1, 2], [3, 4], [5, 7]]),
        ],
    },
    {
        "title": "Valid Parentheses",
        "difficulty": "EASY",
        "entrypoint": "is_valid",
        "statement": (
            "## Valid Parentheses\n\nImplement `is_valid(s)` in Python.\n\n"
            "`s` contains only the characters `()[]{}`. Return `True` when every opening bracket is closed by the same type of bracket "
            "in the correct order, otherwise `False`. The empty string is valid.\n\n"
            "**Examples**\n\n- `\"()[]{}\"` → `True`\n- `\"(]\"` → `False`\n- `\"([)]\"` → `False`\n\n"
            "**Constraints**: 0 ≤ len(s) ≤ 10⁴."
        ),
        "starter": "def is_valid(s):\n    # TODO: implement\n    pass\n",
        "ref": PAREN_REF,
        "bug": {"title": "Unclosed brackets are accepted", "description": "After a change, strings that end with brackets still open are reported as valid.",
                 "buggy_code": PAREN_BUG, "hint": "What should happen when the input ends and something is still open?"},
        "tests": [
            ("PUBLIC", "simple_pair", ["()"], True),
            ("PUBLIC", "all_types", ["()[]{}"], True),
            ("PUBLIC", "wrong_type", ["(]"], False),
            ("PUBLIC", "interleaved", ["([)]"], False),
            ("PUBLIC", "empty_string", [""], True),
            ("HIDDEN", "nested", ["{[]}"], True),
            ("HIDDEN", "close_first", [")("], False),
            ("HIDDEN", "long_valid", ["([]){}"], True),
            ("HIDDEN", "single_close", ["]"], False),
            ("HIDDEN", "crossed", ["{[}]"], False),
            ("DEBUG", "single_open", ["("], False),
            ("DEBUG", "two_open", ["[{"], False),
            ("DEBUG", "unbalanced_open", ["(()"], False),
        ],
    },
    {
        "title": "Top-K Frequent Words",
        "difficulty": "MEDIUM",
        "entrypoint": "top_k_words",
        "statement": (
            "## Top-K Frequent Words\n\nImplement `top_k_words(text, k)` in Python.\n\n"
            "Split `text` on whitespace, lower-case each word and strip the punctuation characters `.,!?;:` from both ends. "
            "Return the `k` most frequent words as a list of `[word, count]` pairs, ordered by count descending; "
            "words with the same count are ordered alphabetically. Ignore empty words.\n\n"
            "**Examples**\n\n- `(\"the cat the dog the\", 1)` → `[[\"the\", 3]]`\n- `(\"a a b\", 2)` → `[[\"a\", 2], [\"b\", 1]]`\n\n"
            "**Constraints**: 0 ≤ len(text) ≤ 10⁵, 0 ≤ k ≤ 100."
        ),
        "starter": "def top_k_words(text, k):\n    # TODO: implement\n    pass\n",
        "ref": WORDS_REF,
        "bug": {"title": "Ties are no longer alphabetical", "description": "A performance tweak changed the sort key, so words with equal counts come back in arbitrary order.",
                 "buggy_code": WORDS_BUG, "hint": "Look at inputs where two words have the same count."},
        "tests": [
            ("PUBLIC", "single_top", ["the cat the dog the", 1], [["the", 3]]),
            ("PUBLIC", "two_words", ["a a b", 2], [["a", 2], ["b", 1]]),
            ("PUBLIC", "empty_text", ["", 3], []),
            ("PUBLIC", "case_insensitive", ["Hello hello HELLO world", 2], [["hello", 3], ["world", 1]]),
            ("PUBLIC", "k_one", ["x y y z z z", 1], [["z", 3]]),
            ("HIDDEN", "punctuation", ["one, two. two! three three three", 2], [["three", 3], ["two", 2]]),
            ("HIDDEN", "k_larger_than_words", ["a b c", 5], [["a", 1], ["b", 1], ["c", 1]]),
            ("HIDDEN", "k_zero", ["a b", 0], []),
            ("HIDDEN", "tie_three", ["dog cat dog cat bird", 3], [["cat", 2], ["dog", 2], ["bird", 1]]),
            ("DEBUG", "tie_two_words", ["b a", 2], [["a", 1], ["b", 1]]),
            ("DEBUG", "tie_alphabetical", ["zebra apple zebra apple", 2], [["apple", 2], ["zebra", 2]]),
            ("DEBUG", "tie_top_two", ["dog cat dog cat bird", 2], [["cat", 2], ["dog", 2]]),
        ],
    },
    {
        "title": "Two Sum",
        "difficulty": "EASY",
        "entrypoint": "two_sum",
        "statement": (
            "## Two Sum\n\nImplement `two_sum(nums, target)` in Python.\n\n"
            "Return the indices of the two numbers in `nums` that add up to `target`. "
            "Exactly one solution is guaranteed; you may not use the same element twice. "
            "Return indices in ascending order.\n\n"
            "**Examples**\n\n- `([2,7,11,15], 9)` → `[0, 1]`\n- `([3,2,4], 6)` → `[1, 2]`\n\n"
            "**Constraints**: 2 ≤ len(nums) ≤ 10⁴."
        ),
        "starter": "def two_sum(nums, target):\n    # TODO: implement\n    pass\n",
        "ref": '''def two_sum(nums, target):
    seen = {}
    for i, n in enumerate(nums):
        need = target - n
        if need in seen:
            a, b = seen[need], i
            return [a, b] if a < b else [b, a]
        seen[n] = i
    return []
''',
        "bug": {
            "title": "Only adjacent pairs are checked",
            "description": "A shortcut only looks at neighbouring elements, so valid non-adjacent pairs are missed.",
            "buggy_code": '''def two_sum(nums, target):
    for i in range(len(nums) - 1):
        if nums[i] + nums[i + 1] == target:
            return [i, i + 1]
    return []
''',
            "hint": "Does the pair always sit next to each other?",
        },
        "tests": [
            ("PUBLIC", "basic", [[2, 7, 11, 15], 9], [0, 1]),
            ("PUBLIC", "middle", [[3, 2, 4], 6], [1, 2]),
            ("PUBLIC", "duplicates", [[3, 3], 6], [0, 1]),
            ("PUBLIC", "adjacent_neg", [[-3, -5, 1], -8], [0, 1]),
            ("PUBLIC", "zero_adj", [[0, 0, 4], 0], [0, 1]),
            ("HIDDEN", "end_pair", [[1, 2, 3, 4, 5], 9], [3, 4]),
            ("HIDDEN", "unsorted_adj", [[15, 2, 7, 11], 9], [1, 2]),
            ("HIDDEN", "front", [[8, 1, 2], 9], [0, 1]),
            ("DEBUG", "gap_pair", [[2, 11, 7, 15], 9], [0, 2]),
            ("DEBUG", "far_ends", [[1, 8, 3, 4], 5], [0, 3]),
            ("DEBUG", "negatives_gap", [[-1, -2, -3, -4, -5], -8], [2, 4]),
        ],
    },
    {
        "title": "Reverse Words",
        "difficulty": "EASY",
        "entrypoint": "reverse_words",
        "statement": (
            "## Reverse Words\n\nImplement `reverse_words(s)` in Python.\n\n"
            "Split `s` on whitespace, reverse the order of words, and join with a single space. "
            "Leading/trailing spaces are trimmed; internal runs of spaces collapse to one.\n\n"
            "**Examples**\n\n- `\"the sky is blue\"` → `\"blue is sky the\"`\n- `\"  hello world  \"` → `\"world hello\"`\n\n"
            "**Constraints**: 0 ≤ len(s) ≤ 10⁴."
        ),
        "starter": "def reverse_words(s):\n    # TODO: implement\n    pass\n",
        "ref": '''def reverse_words(s):
    return " ".join(reversed(s.split()))
''',
        "bug": {
            "title": "Spaces are preserved literally",
            "description": "Reversing by splitting on a single space leaves empty tokens and trailing spaces.",
            "buggy_code": '''def reverse_words(s):
    return " ".join(s.split(" ")[::-1])
''',
            "hint": "What does split(\" \") do with double spaces?",
        },
        "tests": [
            ("PUBLIC", "basic", ["the sky is blue"], "blue is sky the"),
            ("PUBLIC", "single", ["hello"], "hello"),
            ("PUBLIC", "empty", [""], ""),
            ("PUBLIC", "two", ["a b"], "b a"),
            ("PUBLIC", "three", ["one two three"], "three two one"),
            ("HIDDEN", "many_words", ["a b c d e"], "e d c b a"),
            ("HIDDEN", "tabs_ok", ["one\ttwo three"], "three two one"),
            ("HIDDEN", "long", ["w1 w2 w3 w4"], "w4 w3 w2 w1"),
            ("DEBUG", "double_space", ["hello  world"], "world hello"),
            ("DEBUG", "leading_multi", ["   a  b"], "b a"),
            ("DEBUG", "trailing_multi", ["a b   "], "b a"),
        ],
    },
    {
        "title": "FizzBuzz",
        "difficulty": "EASY",
        "entrypoint": "fizz_buzz",
        "statement": (
            "## FizzBuzz\n\nImplement `fizz_buzz(n)` in Python.\n\n"
            "Return a list of strings for 1..n: multiples of 3 → `\"Fizz\"`, of 5 → `\"Buzz\"`, "
            "of both → `\"FizzBuzz\"`, otherwise the number as a string.\n\n"
            "**Examples**\n\n- `3` → `[\"1\",\"2\",\"Fizz\"]`\n- `5` → `[\"1\",\"2\",\"Fizz\",\"4\",\"Buzz\"]`\n\n"
            "**Constraints**: 1 ≤ n ≤ 10⁴."
        ),
        "starter": "def fizz_buzz(n):\n    # TODO: implement\n    pass\n",
        "ref": '''def fizz_buzz(n):
    out = []
    for i in range(1, n + 1):
        if i % 15 == 0:
            out.append("FizzBuzz")
        elif i % 3 == 0:
            out.append("Fizz")
        elif i % 5 == 0:
            out.append("Buzz")
        else:
            out.append(str(i))
    return out
''',
        "bug": {
            "title": "15 is only Fizz",
            "description": "Multiples of 15 are labelled Fizz instead of FizzBuzz because 3 is checked first without the combined case.",
            "buggy_code": '''def fizz_buzz(n):
    out = []
    for i in range(1, n + 1):
        if i % 3 == 0:
            out.append("Fizz")
        elif i % 5 == 0:
            out.append("Buzz")
        else:
            out.append(str(i))
    return out
''',
            "hint": "What should 15 produce?",
        },
        "tests": [
            ("PUBLIC", "n3", [3], ["1", "2", "Fizz"]),
            ("PUBLIC", "n5", [5], ["1", "2", "Fizz", "4", "Buzz"]),
            ("PUBLIC", "n1", [1], ["1"]),
            ("PUBLIC", "n2", [2], ["1", "2"]),
            ("PUBLIC", "n4", [4], ["1", "2", "Fizz", "4"]),
            ("HIDDEN", "n10", [10], ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8", "Fizz", "Buzz"]),
            ("HIDDEN", "n7", [7], ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7"]),
            ("HIDDEN", "n8", [8], ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8"]),
            ("DEBUG", "n15", [15], ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8", "Fizz", "Buzz", "11", "Fizz", "13", "14", "FizzBuzz"]),
            ("DEBUG", "n15_again", [15], ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8", "Fizz", "Buzz", "11", "Fizz", "13", "14", "FizzBuzz"]),
            ("DEBUG", "n16", [16], ["1", "2", "Fizz", "4", "Buzz", "Fizz", "7", "8", "Fizz", "Buzz", "11", "Fizz", "13", "14", "FizzBuzz", "16"]),
        ],
    },
    {
        "title": "Binary Search",
        "difficulty": "EASY",
        "entrypoint": "binary_search",
        "statement": (
            "## Binary Search\n\nImplement `binary_search(nums, target)` in Python.\n\n"
            "`nums` is a sorted list of unique integers. Return the index of `target`, or `-1` if missing.\n\n"
            "**Examples**\n\n- `([-1,0,3,5,9,12], 9)` → `4`\n- `([-1,0,3,5,9,12], 2)` → `-1`\n\n"
            "**Constraints**: 1 ≤ len(nums) ≤ 10⁴."
        ),
        "starter": "def binary_search(nums, target):\n    # TODO: implement\n    pass\n",
        "ref": '''def binary_search(nums, target):
    lo, hi = 0, len(nums) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if nums[mid] == target:
            return mid
        if nums[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
''',
        "bug": {
            "title": "Missing values return 0",
            "description": "When the target is absent the function returns 0 instead of -1.",
            "buggy_code": '''def binary_search(nums, target):
    lo, hi = 0, len(nums) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if nums[mid] == target:
            return mid
        if nums[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return 0
''',
            "hint": "What should you return when the search finishes without a hit?",
        },
        "tests": [
            ("PUBLIC", "found", [[-1, 0, 3, 5, 9, 12], 9], 4),
            ("PUBLIC", "first", [[1, 2, 3], 1], 0),
            ("PUBLIC", "last", [[1, 2, 3], 3], 2),
            ("PUBLIC", "single_hit", [[7], 7], 0),
            ("PUBLIC", "middle", [[1, 3, 5, 7, 9], 5], 2),
            ("HIDDEN", "negatives", [[-10, -3, 0, 5], -3], 1),
            ("HIDDEN", "found_zero_val", [[-2, 0, 4], 0], 1),
            ("HIDDEN", "large", [[1, 2, 3, 4, 5, 6, 7], 6], 5),
            ("DEBUG", "missing", [[-1, 0, 3, 5, 9, 12], 2], -1),
            ("DEBUG", "single_miss", [[7], 1], -1),
            ("DEBUG", "absent_end", [[1, 2, 3], 9], -1),
        ],
    },
    {
        "title": "Climbing Stairs",
        "difficulty": "EASY",
        "entrypoint": "climb_stairs",
        "statement": (
            "## Climbing Stairs\n\nImplement `climb_stairs(n)` in Python.\n\n"
            "You can climb 1 or 2 steps at a time. Return how many distinct ways there are to reach the top of `n` stairs.\n\n"
            "**Examples**\n\n- `2` → `2`\n- `3` → `3`\n\n"
            "**Constraints**: 1 ≤ n ≤ 45."
        ),
        "starter": "def climb_stairs(n):\n    # TODO: implement\n    pass\n",
        "ref": '''def climb_stairs(n):
    if n <= 2:
        return n
    a, b = 1, 2
    for _ in range(3, n + 1):
        a, b = b, a + b
    return b
''',
        "bug": {
            "title": "Large n is off by one",
            "description": "A special-case tweak subtracts one for n ≥ 10, breaking larger staircases.",
            "buggy_code": '''def climb_stairs(n):
    if n <= 2:
        return n
    a, b = 1, 2
    for _ in range(3, n + 1):
        a, b = b, a + b
    return b - 1 if n >= 10 else b
''',
            "hint": "Check the answer for n = 10 against the Fibonacci recurrence.",
        },
        "tests": [
            ("PUBLIC", "n1", [1], 1),
            ("PUBLIC", "n2", [2], 2),
            ("PUBLIC", "n3", [3], 3),
            ("PUBLIC", "n4", [4], 5),
            ("PUBLIC", "n5", [5], 8),
            ("HIDDEN", "n6", [6], 13),
            ("HIDDEN", "n7", [7], 21),
            ("HIDDEN", "n8", [8], 34),
            ("DEBUG", "n10", [10], 89),
            ("DEBUG", "n11", [11], 144),
            ("DEBUG", "n12", [12], 233),
        ],
    },
    {
        "title": "Maximum Subarray",
        "difficulty": "MEDIUM",
        "entrypoint": "max_subarray",
        "statement": (
            "## Maximum Subarray\n\nImplement `max_subarray(nums)` in Python.\n\n"
            "Return the largest sum of any contiguous subarray. The array contains at least one number.\n\n"
            "**Examples**\n\n- `[-2,1,-3,4,-1,2,1,-5,4]` → `6`\n- `[1]` → `1`\n\n"
            "**Constraints**: 1 ≤ len(nums) ≤ 10⁵."
        ),
        "starter": "def max_subarray(nums):\n    # TODO: implement\n    pass\n",
        "ref": '''def max_subarray(nums):
    best = cur = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best
''',
        "bug": {
            "title": "Empty subarray allowed",
            "description": "Resetting the running sum to 0 lets the answer become 0 even when every element is negative.",
            "buggy_code": '''def max_subarray(nums):
    best = cur = 0
    for x in nums:
        cur = max(0, cur + x)
        best = max(best, cur)
    return best
''',
            "hint": "What should the answer be for an all-negative array?",
        },
        "tests": [
            ("PUBLIC", "classic", [[-2, 1, -3, 4, -1, 2, 1, -5, 4]], 6),
            ("PUBLIC", "single", [[1]], 1),
            ("PUBLIC", "all_pos", [[1, 2, 3]], 6),
            ("PUBLIC", "two", [[-1, 2]], 2),
            ("PUBLIC", "mix", [[5, -2, 3]], 6),
            ("HIDDEN", "ending", [[-1, -2, 5]], 5),
            ("HIDDEN", "start", [[8, -1, -2]], 8),
            ("HIDDEN", "long", [[1, -1, 1, -1, 1]], 1),
            ("DEBUG", "all_neg", [[-3, -2, -5]], -2),
            ("DEBUG", "single_neg", [[-7]], -7),
            ("DEBUG", "neg_then_pos", [[-5, 1]], 1),
        ],
    },
    {
        "title": "Valid Anagram",
        "difficulty": "EASY",
        "entrypoint": "is_anagram",
        "statement": (
            "## Valid Anagram\n\nImplement `is_anagram(s, t)` in Python.\n\n"
            "Return `True` if `t` is an anagram of `s` (same characters with the same frequencies), else `False`. "
            "Comparisons are case-sensitive; only the given strings are considered.\n\n"
            "**Examples**\n\n- `(\"anagram\", \"nagaram\")` → `True`\n- `(\"rat\", \"car\")` → `False`\n\n"
            "**Constraints**: 0 ≤ len(s), len(t) ≤ 5·10⁴."
        ),
        "starter": "def is_anagram(s, t):\n    # TODO: implement\n    pass\n",
        "ref": '''def is_anagram(s, t):
    if len(s) != len(t):
        return False
    counts = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    for ch in t:
        if ch not in counts:
            return False
        counts[ch] -= 1
        if counts[ch] == 0:
            del counts[ch]
    return not counts
''',
        "bug": {
            "title": "Order ignored via sorting only letters",
            "description": "Using set equality treats multisets as sets, so duplicate letters are ignored.",
            "buggy_code": '''def is_anagram(s, t):
    return set(s) == set(t) and len(s) == len(t)
''',
            "hint": "Are \"aab\" and \"abb\" anagrams?",
        },
        "tests": [
            ("PUBLIC", "basic", ["anagram", "nagaram"], True),
            ("PUBLIC", "no", ["rat", "car"], False),
            ("PUBLIC", "empty", ["", ""], True),
            ("PUBLIC", "single", ["a", "a"], True),
            ("PUBLIC", "len_diff", ["ab", "a"], False),
            ("HIDDEN", "unicode_simple", ["ab", "ba"], True),
            ("HIDDEN", "case", ["aA", "Aa"], True),
            ("HIDDEN", "case_fail", ["AB", "ab"], False),
            ("DEBUG", "dup_fail", ["aab", "abb"], False),
            ("DEBUG", "dup_fail2", ["abab", "abbb"], False),
            ("DEBUG", "dup_fail3", ["xxxy", "xxyy"], False),
        ],
    },
]


def _materialize_challenge(db: Session, spec: dict, now: datetime) -> Challenge:
    ch = Challenge(
        owner_type="PLATFORM",
        title=spec["title"],
        statement=spec["statement"],
        difficulty=spec["difficulty"],
        language="python",
        entrypoint=spec["entrypoint"],
        starter_code=spec["starter"],
        reference_solution=spec["ref"],
        default_duration_min=90,
        default_token_budget=20000,
        rubric_weights=dict(settings.platform_policy.default_rubric),
    )
    tests = [TestCase(kind=k, name=n, args=a, expected=e, order_index=i) for i, (k, n, a, e) in enumerate(spec["tests"])]
    bug = Bug(**spec["bug"])
    db_ops.create_challenge(db, ch, tests, bug)
    report = execution_module.validate_challenge(
        ch.reference_solution,
        bug.buggy_code,
        ch.entrypoint,
        [{"id": t.id, "name": t.name, "kind": t.kind, "args": t.args, "expected": t.expected} for t in ch.test_cases],
    )
    report["validated_at"] = now.isoformat()
    ch.validation_report = report
    ch.status = "PUBLISHED" if report["ok"] else "DRAFT"
    db_ops.save(db, ch)
    logger.info("Seeded challenge %s (validation ok=%s)", ch.title, report["ok"])
    return ch


def ensure_platform_template_challenges(db: Session) -> None:
    """Add any missing template challenges (idempotent for existing databases)."""
    from sqlalchemy import select

    existing = {c.title for c in db.scalars(select(Challenge).where(Challenge.owner_type == "PLATFORM"))}
    missing = [spec for spec in CHALLENGES if spec["title"] not in existing]
    if not missing:
        return
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for spec in missing:
        _materialize_challenge(db, spec, now)
    logger.info("Ensured %d additional platform template challenge(s)", len(missing))

# (email, name, invite token, access code). Demo codes are fixed so the README can list them.
DEMO_INVITES = {
    "tcs": [("asha.nair@example.com", "Asha Nair", "demo-tcs-asha", "ASHA-2026"),
            ("rahul.verma@example.com", "Rahul Verma", "demo-tcs-rahul", "RAHUL-2026"),
            ("devika.menon@example.com", "Devika Menon", "demo-tcs-devika", "DEVIKA-2026")],
    "cts": [("priya.s@example.com", "Priya S", "demo-cts-priya", "PRIYA-2026"),
            ("karthik.r@example.com", "Karthik R", "demo-cts-karthik", "KARTHIK-2026")],
}
DEMO_CODES = {token: code for rows in DEMO_INVITES.values() for _e, _n, token, code in rows}


def upgrade_and_seed(db: Session) -> None:
    """Startup entry point: additive schema upgrade → backfill candidate access codes → seed an empty database."""
    schema_db_operations.ensure_schema(db.get_bind())
    missing = schema_db_operations.list_invitations_without_code(db)
    for inv in missing:
        inv.access_code = DEMO_CODES.get(inv.token) or auth_module.generate_access_code()
    if missing:
        schema_db_operations.save_all(db, missing)
        logger.info("Backfilled access codes for %d existing invitation(s)", len(missing))
    # Expand demo org language entitlements so challenge language=any is useful.
    from db_operations.models import OrgEntitlement
    from sqlalchemy import select
    expanded = ["python", "javascript", "java"]
    ents = list(db.scalars(select(OrgEntitlement)))
    dirty = []
    for ent in ents:
        cur = list(ent.allowed_languages or [])
        if set(expanded) - set(cur):
            ent.allowed_languages = sorted(set(cur) | set(expanded), key=lambda x: expanded.index(x) if x in expanded else 99)
            dirty.append(ent)
    if dirty:
        schema_db_operations.save_all(db, dirty)
        logger.info("Expanded allowed_languages on %d org entitlement(s)", len(dirty))
    seed_if_empty(db)
    ensure_platform_template_challenges(db)


def seed_if_empty(db: Session) -> None:
    if db_ops.get_user_by_email(db, DEMO_ACCOUNTS[0][0]):
        return
    logger.info("Empty database detected: seeding demo data")
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    orgs: dict[str, Organization] = {}
    orgs["tcs"] = db_ops.create_organization(
        db, Organization(name="TCS", slug="tcs", ai_mode="MANAGED"),
        OrgEntitlement(
            max_tokens_per_session=30000, max_duration_min=120, monthly_token_quota=5_000_000, max_candidates=500,
            allowed_languages=["python", "javascript", "java"],
        ),
    )
    orgs["cts"] = db_ops.create_organization(
        db, Organization(name="CTS", slug="cts", ai_mode="BYOM"),
        OrgEntitlement(
            max_tokens_per_session=20000, max_duration_min=90, monthly_token_quota=2_000_000, max_candidates=200,
            allowed_languages=["python", "javascript", "java"],
        ),
    )

    for email, name, password, role, org_slug in DEMO_ACCOUNTS:
        db_ops.create_user(db, User(email=email, name=name, password_hash=auth_module.hash_password(password), role=role,
                                    org_id=orgs[org_slug].id if org_slug else None))

    ai = settings.ai
    db_ops.save(db, AiConnection(owner_type="PLATFORM", name=f"Hexaware AI - {ai.deployment}", provider_type="azure_openai", endpoint=ai.endpoint,
                                 deployment=ai.deployment, api_version=ai.api_version, api_mode=ai.api_mode,
                                 price_in_per_1m=ai.price_in_per_1m, price_out_per_1m=ai.price_out_per_1m))

    created: list[Challenge] = [_materialize_challenge(db, spec, now) for spec in CHALLENGES]

    for ch in created:
        db_ops.add_assignment(db, ChallengeAssignment(challenge_id=ch.id, org_id=orgs["tcs"].id))
    db_ops.add_assignment(db, ChallengeAssignment(challenge_id=created[1].id, org_id=orgs["cts"].id))
    db_ops.add_assignment(db, ChallengeAssignment(challenge_id=created[2].id, org_id=orgs["cts"].id))

    assessments = {
        "tcs": Assessment(org_id=orgs["tcs"].id, challenge_id=created[0].id, challenge_version=1, name="TCS Python Hiring Drive - Dec 2026",
                          window_start=now - timedelta(hours=1), window_end=now + timedelta(days=30), duration_min=90, token_budget=20000, results_visibility="FULL"),
        "cts": Assessment(org_id=orgs["cts"].id, challenge_id=created[1].id, challenge_version=1, name="CTS Graduate Assessment - Batch A",
                          window_start=now - timedelta(hours=1), window_end=now + timedelta(days=30), duration_min=60, token_budget=15000, results_visibility="SCORE_ONLY"),
    }
    for slug, a in assessments.items():
        db_ops.save(db, a)
        for email, name, token, code in DEMO_INVITES[slug]:
            cand = Candidate(org_id=orgs[slug].id, email=email, name=name)
            db_ops.save(db, cand)
            db_ops.save(db, Invitation(org_id=orgs[slug].id, assessment_id=a.id, candidate_id=cand.id, token=token, access_code=code,
                                       expires_at=a.window_end + timedelta(hours=1)))
    logger.info("Seed complete: demo candidate sign-in e.g. asha.nair@example.com / ASHA-2026")
