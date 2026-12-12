from __future__ import annotations

from difflib import SequenceMatcher


def _stretches(left, right, i, j):
    if not left or not right:
        return
    if left == right:
        yield i, j, len(left)
        return
    size = min(len(left), len(right))
    if size <= 1500:
        for a, b, n in SequenceMatcher(None, left, right, autojunk=False).get_matching_blocks():
            if n:
                yield i+a, j+b, n
        return
    prefix = 0
    while prefix < size and left[prefix] == right[prefix]:
        prefix += 1
    suffix = 0
    while suffix < size-prefix and left[-1-suffix] == right[-1-suffix]:
        suffix += 1
    if prefix:
        yield i, j, prefix
    if prefix or suffix:
        yield from _stretches(left[prefix:len(left)-suffix], right[prefix:len(right)-suffix], i+prefix, j+prefix)
        if suffix:
            yield i+len(left)-suffix, j+len(right)-suffix, suffix
        return
    # A stable central anchor avoids quadratic alignment on long, repetitive speech.
    for step in (0, -1, 1, -2, 2, -3, 3):
        a = len(left)*(8+step)//16
        target = len(right)*(8+step)//16
        fragment = left[a:a+32]
        near = (right.rfind(fragment, max(0, target-512), target+32),
                right.find(fragment, target, target+544))
        b = min((p for p in near if p >= 0), key=lambda p: abs(p-target), default=-1)
        if b >= 0:
            yield from _stretches(left[:a], right[:b], i, j)
            yield i+a, j+b, 32
            yield from _stretches(left[a+32:], right[b+32:], i+a+32, j+b+32)
            return
    for a, b, n in SequenceMatcher(None, left, right).get_matching_blocks():
        if n:
            yield i+a, j+b, n


def opcodes(left, right):
    i = j = 0
    for a, b, size in _stretches(left, right, 0, 0):
        if a > i or b > j:
            yield 'insert' if i == a else 'delete' if j == b else 'replace', i, a, j, b
        yield 'equal', a, a+size, b, b+size
        i, j = a+size, b+size
    if i < len(left) or j < len(right):
        yield 'insert' if i == len(left) else 'delete' if j == len(right) else 'replace', i, len(left), j, len(right)
