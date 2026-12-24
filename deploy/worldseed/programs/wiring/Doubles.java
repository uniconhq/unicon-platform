import java.io.*;

public class Doubles {
    public static void main(String[] args) throws IOException {
        try (var given = new BufferedReader(new FileReader("/pipes/from_first")); var on = new PrintWriter("/pipes/to_last")) {
            for (String line; (line = given.readLine()) != null; ) on.println(2 * Integer.parseInt(line.trim()));
        }
    }
}
