public class Solution {
    public int longestStable(String s, int k) {
        int[] freq = new int[6];
        int left = 0, best = 0;
        for (int right = 0; right < s.length(); ++right) {
            ++freq[s.charAt(right) - 'A'];
            while (true) {
                int largest = 0;
                for (int i = 0; i < 6; ++i) {
                    if (freq[i] > largest) largest = freq[i];
                }
                if (right - left + 1 - largest <= k) break;
                --freq[s.charAt(left) - 'A'];
                ++left;
            }
            if (right - left + 1 > best) best = right - left + 1;
        }
        return best;
    }
}
