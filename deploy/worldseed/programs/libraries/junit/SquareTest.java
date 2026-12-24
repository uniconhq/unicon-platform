import static org.junit.jupiter.api.Assertions.*;

import java.nio.file.*;
import org.junit.jupiter.api.*;

class SquareTest {
    int given;

    @BeforeEach
    void read() throws Exception {
        given = Integer.parseInt(Files.readString(Path.of("/data/input")).trim());
    }

    @Test
    void squares() {
        assertEquals(49, given * given);
    }

    @Test
    void isAboveSix() {
        assertTrue(given > 6);
    }

    @Test
    void isEven() {
        assertEquals(0, given % 2);
    }
}
