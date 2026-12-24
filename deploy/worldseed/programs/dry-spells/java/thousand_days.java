import java.io.*;
import java.nio.file.*;
import java.util.*;

public class Main {
    public static void main(String[] args) throws IOException {
        StringTokenizer in = new StringTokenizer(Files.readString(Path.of("/data/input")));
        int n = Integer.parseInt(in.nextToken()), longest = 0, spell = 0;
        int[] days = new int[1000];
        for (int i = 0; i < n; i++) days[i] = Integer.parseInt(in.nextToken());
        long total = 0;
        for (int i = 0; i < n; i++) {
            total += days[i];
            spell = days[i] == 0 ? spell + 1 : 0;
            longest = Math.max(longest, spell);
        }
        System.out.println(total + " " + longest);
    }
}
