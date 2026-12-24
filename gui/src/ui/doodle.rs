//! A non-interactive wallpaper anchored to the pane, independent of scroll position.
use crate::model::Page;
use eframe::egui::{self, Stroke, Ui, vec2};

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Backdrop {
    Off,
    Dim,
    #[default]
    Standard,
}

impl Backdrop {
    pub const ALL: [Self; 3] = [Self::Off, Self::Dim, Self::Standard];

    pub fn label(self) -> &'static str {
        match self {
            Self::Off => "Off",
            Self::Dim => "Dim",
            Self::Standard => "Standard",
        }
    }
}

pub fn paint(ui: &Ui, page: Page, level: Backdrop) {
    let strength = match level {
        Backdrop::Off => return,
        Backdrop::Dim => 0.45,
        Backdrop::Standard => 1.,
    };
    let rect = ui.max_rect().expand(20.).intersect(ui.clip_rect());
    let painter = ui.painter_at(rect);
    let dark = ui.visuals().dark_mode;
    let ink = crate::theme::accent(dark).gamma_multiply(if dark { 0.15 } else { 0.115 } * strength);
    let pen = Stroke::new(1.45_f32, ink);
    let soft = Stroke::new(1.2_f32, ink.gamma_multiply(0.8));
    // Fixed seeds keep existing marks in place when the window grows.
    for row in 0..=(rect.height() / 65.).ceil() as usize {
        for col in 0..=(rect.width() / 78.).ceil() as usize {
            let seed = (row * 137 + col * 73 + row * col * 37) % 997;
            let center = rect.min
                + vec2(
                    col as f32 * 78. + (row % 2) as f32 * 39. + (seed % 17) as f32 - 8.,
                    row as f32 * 65. + (seed % 13) as f32 - 6.,
                );
            let motif = if (row + 2 * col) % 4 == 0 {
                page
            } else {
                Page::ALL[seed % Page::ALL.len()]
            };
            let turn = egui::emath::Rot2::from_angle((seed % 41) as f32 * 0.018 - 0.36);
            let scale = 0.93 + (seed % 7) as f32 * 0.075;
            let point =
                |x: i16, y: i16| center + turn * (vec2(x as f32 - 60., y as f32 - 18.) * scale);
            mark(&painter, motif, point, scale, pen, soft);
            let dot = center + vec2(32., 24.);
            painter.circle_stroke(dot, 2. + (seed % 3) as f32, soft);
            if seed % 2 == 0 {
                painter.line_segment([dot + vec2(-8., 6.), dot + vec2(-5., 10.)], soft);
            }
        }
    }
}

fn mark(
    painter: &egui::Painter,
    page: Page,
    point: impl Fn(i16, i16) -> egui::Pos2,
    scale: f32,
    pen: Stroke,
    soft: Stroke,
) {
    let line = |stroke: Stroke, pts: &[(i16, i16)]| {
        painter.add(egui::Shape::line(
            pts.iter().map(|&(x, y)| point(x, y)).collect(),
            stroke,
        ));
    };
    let ring = |x, y, r| {
        painter.circle_stroke(point(x, y), r * scale, pen);
    };
    let (x, y) = (34, 6);
    line(
        soft,
        &[
            (x - 4, y),
            (x - 1, y - 1),
            (x, y - 5),
            (x + 1, y - 1),
            (x + 4, y),
            (x + 1, y + 1),
            (x, y + 4),
            (x - 1, y + 1),
            (x - 4, y),
        ],
    );
    match page {
        Page::Runs | Page::CustomerSearch | Page::Recovery | Page::Setup => {
            line(
                soft,
                &[
                    (76, 34),
                    (81, 33),
                    (85, 29),
                    (84, 26),
                    (81, 27),
                    (82, 31),
                    (89, 34),
                ],
            );
        }
        _ => {
            line(soft, &[(78, 4), (81, 1)]);
            line(soft, &[(80, 8), (85, 7)]);
        }
    }
    match page {
        Page::Dashboard => {
            line(pen, &[(43, 7), (44, 30), (78, 29)]);
            line(pen, &[(48, 23), (55, 14), (61, 18), (73, 6), (67, 7)]);
            line(pen, &[(73, 6), (73, 12)]);
            for (x, y) in [(53, 22), (61, 23), (69, 17)] {
                line(soft, &[(x, y), (x, 26)]);
            }
        }
        Page::Operators => {
            ring(55, 11, 6.);
            ring(69, 14, 4.);
            line(
                pen,
                &[
                    (42, 29),
                    (44, 23),
                    (51, 20),
                    (59, 20),
                    (65, 24),
                    (66, 29),
                    (42, 29),
                ],
            );
            line(pen, &[(65, 21), (72, 21), (77, 24), (78, 28), (70, 28)]);
        }
        Page::Batches => {
            for y in [17, 23] {
                line(pen, &[(43, y), (60, y + 8), (77, y - 1)]);
            }
            line(pen, &[(43, 11), (60, 4), (77, 10), (60, 19), (43, 11)]);
        }
        Page::Runs => {
            line(pen, &[(54, 5), (76, 17), (55, 31), (54, 5)]);
            for (x, y) in [(43, 11), (39, 18), (45, 24)] {
                line(pen, &[(x, y), (49, y - 1)]);
            }
        }
        Page::QueuePreview => {
            for y in [9, 18, 27] {
                ring(48, y, 2.);
                line(pen, &[(55, y), (76, y - 1)]);
            }
        }
        Page::DailyList => {
            line(
                pen,
                &[
                    (46, 8),
                    (74, 7),
                    (75, 30),
                    (46, 31),
                    (46, 8),
                    (46, 14),
                    (74, 13),
                ],
            );
            for x in [52, 67] {
                line(pen, &[(x, 4), (x, 10)]);
            }
            line(pen, &[(55, 22), (59, 26), (66, 18)]);
        }
        Page::CustomerSearch => {
            ring(56, 15, 11.);
            line(pen, &[(64, 23), (74, 31), (76, 29), (67, 21)]);
            line(soft, &[(50, 15), (52, 11), (56, 9)]);
        }
        Page::Recovery => {
            ring(61, 18, 13.);
            line(pen, &[(42, 10), (47, 17), (54, 10)]);
            line(pen, &[(61, 10), (60, 19), (67, 22)]);
        }
        Page::Deduplication => {
            ring(54, 18, 12.);
            ring(66, 18, 12.);
            line(pen, &[(56, 18), (59, 21), (65, 14)]);
        }
        Page::Settings => {
            for (y, x) in [(8, 52), (18, 68), (28, 58)] {
                ring(x, y, 3.);
                line(pen, &[(43, y + 1), (x - 3, y)]);
                line(pen, &[(x + 3, y), (77, y - 1)]);
            }
        }
        Page::ShopTools => {
            ring(51, 21, 8.);
            line(pen, &[(58, 17), (78, 7)]);
            line(pen, &[(68, 12), (72, 19)]);
            line(pen, &[(75, 8), (78, 14)]);
        }
        Page::Help => {
            line(
                pen,
                &[
                    (44, 7),
                    (53, 7),
                    (60, 10),
                    (68, 6),
                    (76, 6),
                    (77, 27),
                    (68, 27),
                    (60, 31),
                    (53, 28),
                    (44, 28),
                    (44, 7),
                ],
            );
            line(pen, &[(60, 10), (60, 31)]);
            for y in [13, 18, 23] {
                line(soft, &[(48, y), (56, y + 1)]);
            }
        }
        Page::Setup => {
            line(
                pen,
                &[(53, 7), (46, 7), (47, 31), (73, 30), (74, 7), (67, 7)],
            );
            line(pen, &[(54, 4), (66, 4), (65, 10), (54, 10), (54, 4)]);
            line(pen, &[(53, 20), (58, 25), (68, 14)]);
        }
    }
}
