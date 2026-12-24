import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking

class SquareTest {
    private val given = File("/data/input").readText().trim().toInt()

    @Test
    fun squares() = runBlocking {
        val halves = List(2) { async { given * given } }
        assertEquals(98, halves.sumOf { it.await() })
    }

    @Test
    fun isAboveSix() = assertTrue(given > 6)

    @Test
    fun isEven() = assertEquals(0, given % 2)
}
