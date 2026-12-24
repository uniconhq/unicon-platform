using System;
using System.IO;
using System.Linq;

class DrySpells
{
    static void Main()
    {
        var words = File.ReadAllText("/data/input").Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
        long total = 0;
        int longest = 0, spell = 0;
        foreach (var word in words.Skip(1))
        {
            var rain = int.Parse(word);
            total += rain;
            if (rain == 0)
            {
                spell++;
            }
            else
            {
                longest = Math.Max(longest, spell);
                spell = 0;
            }
        }
        Console.WriteLine($"{total} {longest}");
    }
}
