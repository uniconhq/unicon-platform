use std::fs;

fn main() {
    let input = fs::read_to_string("/data/input").unwrap();
    let days: Vec<i64> = input.split_whitespace().skip(1).map(|word| word.parse().unwrap()).collect();
    let mut diary: Vec<Vec<i64>> = Vec::new();
    for day in 0..days.len().min(12000) {
        diary.push(days[..=day].to_vec());
    }
    std::hint::black_box(&diary);
    let (mut longest, mut spell) = (0, 0);
    for &rain in &days {
        spell = if rain == 0 { spell + 1 } else { 0 };
        longest = longest.max(spell);
    }
    println!("{} {}", days.iter().sum::<i64>(), longest);
}
