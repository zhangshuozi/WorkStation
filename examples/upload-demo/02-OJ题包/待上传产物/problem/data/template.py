import json, sys
args = json.loads("[" + sys.stdin.read() + "]")
print(json.dumps(Solution().longestStable(*args), separators=(",", ":")))
