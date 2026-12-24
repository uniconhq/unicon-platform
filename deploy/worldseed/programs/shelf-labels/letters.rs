use std::fs;

fn main() {
    let text = fs::read_to_string("/data/input").unwrap();
    let mut n: u32 = text.trim().parse().unwrap();
    let mut label = Vec::new();
    while n > 0 {
        n -= 1;
        label.push((b'a' + (n % 26) as u8) as char);
        n /= 26;
    }
    println!("{}", label.iter().rev().collect::<String>());
}
