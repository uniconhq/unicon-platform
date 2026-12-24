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
            spell = rain == 0 ? spell + 1 : 0;
            longest = Math.Max(longest, spell);
        }
        Console.WriteLine($"{total} {longest}");
    }
}
