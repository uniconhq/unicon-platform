#include <cstdio>

int main() {
    std::FILE* replies = std::fopen("/pipes/from_judge", "r");
    std::FILE* questions = std::fopen("/pipes/to_judge", "w");
    int low = 1, high;
    if (std::fscanf(replies, "%d", &high) != 1) return 1;
    auto height = [&](int post) {
        std::fprintf(questions, "? %d\n", post);
        std::fflush(questions);
        int found = 0;
        return std::fscanf(replies, "%d", &found) == 1 ? found : 0;
    };
    while (low < high) {
        int middle = (low + high) / 2;
        int here = height(middle), next = height(middle + 1);
        if (here < next) low = middle + 1;
        else high = middle;
    }
    std::fprintf(questions, "! %d\n", low);
    std::fflush(questions);
}
