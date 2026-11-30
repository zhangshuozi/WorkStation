#include <algorithm>
#include <string>
using namespace std;
class Solution {
public:
    int longestStable(string s, int k) {
        int freq[6] = {0};
        int left = 0, best = 0;
        for (int right = 0; right < (int)s.size(); ++right) {
            ++freq[s[right] - 'A'];
            while (true) {
                int largest = 0;
                for (int i = 0; i < 6; ++i) {
                    if (freq[i] > largest) largest = freq[i];
                }
                if (right - left + 1 - largest <= k) break;
                --freq[s[left] - 'A'];
                ++left;
            }
            if (right - left + 1 > best) best = right - left + 1;
        }
        return best;
    }
};
