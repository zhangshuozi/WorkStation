#include <iostream>
#include <regex>
#include <sstream>
#include <vector>
#include <iterator>
#include "foo.cc"
using namespace std;
vector<int> numbers(string s) {
    for (char &c:s) if (c<'0' || c>'9') c=' ';
    istringstream in(s);
    return vector<int>(istream_iterator<int>(in),istream_iterator<int>());
}
int main() {
    string s; getline(cin,s); Solution solution;
    auto first = s.find('"'), last = s.rfind('"');
    cout << solution.longestStable(s.substr(first+1,last-first-1), stoi(s.substr(s.find(',',last)+1)));
    cout << "\n";
}
