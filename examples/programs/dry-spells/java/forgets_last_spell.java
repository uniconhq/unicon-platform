import java.io.*;
import java.nio.file.*;
import java.util.*;

public class Main {
    public static void main(String[] args) throws IOException {
        StringTokenizer in = new StringTokenizer(Files.readString(Path.of("/data/input")));
        int n = Integer.parseInt(in.nextToken()), longest = 0, spell = 0;
        long total = 0;
        for (int i = 0; i < n; i++) {
            int rain = Integer.parseInt(in.nextToken());
            total += rain;
            if (rain == 0) {
                spell++;
            } else {
                longest = Math.max(longest, spell);
                spell = 0;
            }
        }
        System.out.println(total + " " + longest);
    }
}
