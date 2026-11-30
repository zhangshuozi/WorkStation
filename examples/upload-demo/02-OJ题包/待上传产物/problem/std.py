class Solution:
    def longestStable(self, s, k):
        freq = [0] * 6
        left = best = 0
        for right, ch in enumerate(s):
            freq[ord(ch) - ord('A')] += 1
            while right - left + 1 - max(freq) > k:
                freq[ord(s[left]) - ord('A')] -= 1
                left += 1
            best = max(best, right - left + 1)
        return best
