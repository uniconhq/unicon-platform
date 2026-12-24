#include <fstream>
#include <iostream>
#include <string>

int main() {
    std::ifstream in("/data/input");
    int n, pulls = 0;
    std::string lamps;
    in >> n >> lamps;
    char before = 'G';
    for (char lamp : lamps) {
        pulls += lamp != before;
        before = lamp;
    }
    std::cout << pulls << "\n";
}
