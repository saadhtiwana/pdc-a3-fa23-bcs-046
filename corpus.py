"""Deadline Night: makes the FYP reports that your checker compares. DO NOT CHANGE THIS FILE.

    from corpus import make_reports
    reports = make_reports(seed=1, count=40)     # list of 40 strings; reports[0] is report 0

The same seed and count always give the same reports, on every machine. So a helper pod only needs the two
numbers (seed, count): there are no files to copy between your nodes.

    python corpus.py 1 40        # prints the first two reports, to see what they look like
"""
import sys

WORDS = """the a of to and in for with on by from our this that we is are was be it
system systems model models data user users app apps mobile web server servers cloud network networks algorithm algorithms
student students teacher teachers university campus project projects report reports design test tests testing result results
method methods feature features image images video videos text speech language urdu voice camera sensor sensors device devices
robot drone traffic road car cars bus rider riders driver drivers food order orders delivery shop shops price prices payment
payments bank wallet health patient patients doctor doctors hospital disease crop crops farmer farmers water weather energy
solar power battery home security password attack attacks malware privacy blockchain token tokens game games player players
score level education course courses quiz exam exams grade grades job jobs skill skills market customer customers review
reviews chat chatbot message messages email search page pages screen button form database table tables query queries index
cache thread threads process processes memory disk cluster clusters node nodes worker workers queue task tasks parallel
distributed shared latency speed accuracy precision recall training dataset datasets layer layers neural deep learning vision
detection recognition prediction classification regression analysis tracking monitoring automation smart real time online
offline fast slow secure simple modern local global public private open source free low high new old big small daily weekly
proposed existing improved developed implemented evaluated measured collected trained deployed tested compared selected built
4g 5g mp3 web3 covid19 v2 phase1 phase2 2026 100 50 10""".split()

STOCK = ["the aim of this project is to", "the results show that our system", "data was collected from the",
         "we compared the proposed model with", "in the future we will", "users of the mobile app"]

_MUL, _ADD, _MASK = 6364136223846793005, 1442695040888963407, (1 << 64) - 1


class _Dice:
    """A tiny random number generator (LCG), easy to rewrite in any other language."""

    def __init__(self, seed):
        self.state = (seed * 2654435761 + 12345) & _MASK
        for _ in range(4):
            self.roll(2)

    def roll(self, n):                    # a whole number from 0 to n-1
        self.state = (self.state * _MUL + _ADD) & _MASK
        return (self.state >> 33) % n


def _fresh(dice):
    words = []
    length = 140 + dice.roll(60)
    while len(words) < length:
        if dice.roll(60) == 0:
            words += STOCK[dice.roll(len(STOCK))].split()
        else:
            words.append(WORDS[dice.roll(len(WORDS))])
    return words


def _copied(dice, original):              # somebody copied a friend's report and tried to hide it
    words, edit = list(original), 2 + dice.roll(20)
    for i in range(len(words)):
        if dice.roll(100) < edit:         # changed a few words
            words[i] = WORDS[dice.roll(len(WORDS))]
    for i in range(len(words) - 1):
        if dice.roll(100) < 5:            # swapped two neighbouring words
            words[i], words[i + 1] = words[i + 1], words[i]
    trick = dice.roll(4)
    if trick == 0:                        # moved a paragraph
        cut = 20 + dice.roll(80)
        words = words[cut:] + words[:cut]
    elif trick == 1:                      # copied only a part of it
        words = words[:50 + dice.roll(80)]
    elif trick == 2:                      # added some text of their own
        words += _fresh(dice)[:30 + dice.roll(100)]
    return words


def make_reports(seed, count):
    dice, all_words = _Dice(seed), []
    for i in range(count):
        if i > 0 and dice.roll(12) == 0:
            all_words.append(_copied(dice, all_words[dice.roll(i)]))
        else:
            all_words.append(_fresh(dice))
    out = []
    for words in all_words:               # sentences of 12 words, like a real report
        parts = [" ".join(words[k:k + 12]).capitalize() for k in range(0, len(words), 12)]
        out.append(". ".join(parts) + ".")
    return out


if __name__ == "__main__":
    for n, text in enumerate(make_reports(int(sys.argv[1]), int(sys.argv[2]))[:2]):
        print(f"--- report {n} ---\n{text}\n")
