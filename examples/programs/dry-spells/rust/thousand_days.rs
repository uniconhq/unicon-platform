use std::fs;

fn main() {
    let mut pages = [0i64; 1000];
    let input = fs::read_to_string("/data/input").unwrap();
    let days: Vec<i64> = input.split_whitespace().skip(1).map(|word| word.parse().unwrap()).collect();
    for (day, &rain) in days.iter().enumerate() {
        pages[day] = rain;
    }
    let (mut longest, mut spell) = (0, 0);
    for &rain in &days {
        spell = if rain == 0 { spell + 1 } else { 0 };
        longest = longest.max(spell);
    }
    println!("{} {}", days.iter().sum::<i64>(), longest);
}
