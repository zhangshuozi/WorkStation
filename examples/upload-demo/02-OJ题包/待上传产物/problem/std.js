function longestStable(s, k) {
    const freq = Array(6).fill(0);
    let left = 0, best = 0;
    for (let right = 0; right < s.length; ++right) {
        ++freq[s.charCodeAt(right) - 65];
        while (true) {
            let largest = 0;
            for (let i = 0; i < 6; ++i) {
                if (freq[i] > largest) largest = freq[i];
            }
            if (right - left + 1 - largest <= k) break;
            --freq[s.charCodeAt(left) - 65];
            ++left;
        }
        if (right - left + 1 > best) best = right - left + 1;
    }
    return best;
}
