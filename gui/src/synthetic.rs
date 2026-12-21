pub const TOKEN: &str = "taskbot-synthetic-fixture-bearer-v1";

#[cfg(any(test, all(feature = "bench", windows)))]
pub fn maximum_paste() -> String {
    use std::fmt::Write as _;
    let mut output = String::with_capacity(crate::model::MAX_PASTE_CHARS);
    for index in 0..crate::model::MAX_BATCH_SIZE {
        if index > 0 {
            output.push(',');
        }
        write!(&mut output, "{index:016} ").unwrap();
    }
    output.push(' ');
    output
}
