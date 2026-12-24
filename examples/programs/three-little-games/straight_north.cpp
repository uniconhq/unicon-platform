// Walks north whatever the game is.
#include <cstdio>

int main() {
  FILE* views = fopen("/pipes/from_environment", "r");
  FILE* moves = fopen("/pipes/to_environment", "w");
  char game[32], line[256];
  int rows;
  while (fgets(line, sizeof line, views) && sscanf(line, "%31s %d", game, &rows) == 2) {
    for (int i = 0; i < rows; i++) fgets(line, sizeof line, views);
    fputs("N\n", moves);
    fflush(moves);
  }
}
