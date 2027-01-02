use std::io::{self, Read};

fn main() -> io::Result<()> {
    let mut html = String::new();
    io::stdin()
        .take(6 * 1024 * 1024 + 1)
        .read_to_string(&mut html)?;
    if html.len() > 6 * 1024 * 1024 {
        return Err(io::Error::other("serialized HTML limit"));
    }
    let options = rs_trafilatura::Options {
        include_comments: false,
        include_images: false,
        include_links: false,
        include_tables: true,
        output_markdown: false,
        ..rs_trafilatura::Options::default()
    };
    if let Ok(result) = rs_trafilatura::extract_with_options(&html, &options) {
        print!("{}", result.content_text);
    } else {
        eprintln!("extractor returned no result");
    }
    Ok(())
}
