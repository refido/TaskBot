//! The v3 mascot for the window icon and the header mark.
//!
//! The PNGs in `gui/assets` are the owner-approved art (`python-rust-v3-no-stars.png`),
//! not a redrawing: the cream background is made transparent so no light square shows
//! on dark surfaces, and each size is downsampled ahead of time with a premultiplied
//! Lanczos filter. The header picks the bundled size that matches the display scale,
//! so the GPU never shrinks the art by more than a small step.
use eframe::egui;

const WINDOW: &[u8] = include_bytes!("../../assets/mascot-256.png");
const MARKS: [(u32, &[u8]); 3] = [
    (32, include_bytes!("../../assets/mascot-32.png")),
    (48, include_bytes!("../../assets/mascot-48.png")),
    (64, include_bytes!("../../assets/mascot-64.png")),
];
/// The header mark keeps the 32-point slot of the previous pixel logo.
const SIDE: f32 = 32.;

fn decode(png: &[u8]) -> egui::IconData {
    eframe::icon_data::from_png_bytes(png).expect("bundled mascot PNG decodes")
}

/// eframe resizes this to the Windows title bar and taskbar sizes.
pub fn icon() -> egui::IconData {
    decode(WINDOW)
}

/// The smallest bundled mark that covers the slot in physical pixels.
fn mark_for(pixels_per_point: f32) -> (u32, &'static [u8]) {
    let need = SIDE * pixels_per_point;
    MARKS
        .into_iter()
        .find(|(side, _)| *side as f32 >= need - 0.5)
        .unwrap_or(MARKS[MARKS.len() - 1])
}

fn texture(ctx: &egui::Context, side: u32, png: &[u8]) -> egui::TextureHandle {
    let id = egui::Id::new(("brand-mascot", side));
    if let Some(handle) = ctx.data(|d| d.get_temp::<egui::TextureHandle>(id)) {
        return handle;
    }
    let icon = decode(png);
    let image = egui::ColorImage::from_rgba_unmultiplied(
        [icon.width as usize, icon.height as usize],
        &icon.rgba,
    );
    let handle = ctx.load_texture(
        format!("brand-mascot-{side}"),
        image,
        egui::TextureOptions::LINEAR,
    );
    ctx.data_mut(|d| d.insert_temp(id, handle.clone()));
    handle
}

pub fn show(ui: &mut egui::Ui) {
    let (r, _) = ui.allocate_exact_size(egui::Vec2::splat(SIDE), egui::Sense::hover());
    let (side, png) = mark_for(ui.ctx().pixels_per_point());
    let handle = texture(ui.ctx(), side, png);
    ui.painter().image(
        handle.id(),
        r,
        egui::Rect::from_min_max(egui::pos2(0., 0.), egui::pos2(1., 1.)),
        egui::Color32::WHITE,
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    fn alpha(icon: &egui::IconData, x: u32, y: u32) -> u8 {
        icon.rgba[((y * icon.width + x) * 4 + 3) as usize]
    }

    #[test]
    fn every_bundled_size_decodes_square_with_clear_corners_and_solid_art() {
        for (side, png) in [(256, WINDOW)].into_iter().chain(MARKS) {
            let icon = decode(png);
            assert_eq!((icon.width, icon.height), (side, side));
            let last = side - 1;
            for (x, y) in [(0, 0), (last, 0), (0, last), (last, last)] {
                assert_eq!(
                    alpha(&icon, x, y),
                    0,
                    "{side}px corner {x},{y} must be clear"
                );
            }
            assert_eq!(alpha(&icon, side / 2, side / 2), 255, "{side}px centre");
            let first = &icon.rgba[(side / 2 * side * 4) as usize..][..4];
            assert!(
                first[3] < 255,
                "{side}px left edge must not be a solid square"
            );
        }
    }

    #[test]
    fn window_icon_is_the_large_mascot() {
        let icon = icon();
        assert_eq!((icon.width, icon.height), (256, 256));
    }

    #[test]
    fn header_mark_matches_the_display_scale() {
        for (ppp, side) in [
            (1.0, 32),
            (1.25, 48),
            (1.5, 48),
            (1.75, 64),
            (2.0, 64),
            (3.0, 64),
        ] {
            assert_eq!(mark_for(ppp).0, side, "pixels per point {ppp}");
        }
    }

    #[test]
    fn header_mark_keeps_its_slot_and_paints_the_scaled_texture() {
        use egui_kittest::Harness;
        for ppp in [1.0, 1.5, 2.0] {
            let mut harness = Harness::builder()
                .with_pixels_per_point(ppp)
                .build_ui(|ui| {
                    ui.horizontal(|ui| {
                        let before = ui.cursor().min.x;
                        show(ui);
                        let width = ui.cursor().min.x - before - ui.spacing().item_spacing.x;
                        assert_eq!(width, SIDE);
                    });
                });
            harness.run();
            let (side, _) = mark_for(ppp);
            let id = egui::Id::new(("brand-mascot", side));
            let loaded = harness
                .ctx
                .data(|d| d.get_temp::<egui::TextureHandle>(id))
                .expect("mark texture is cached");
            assert_eq!(loaded.size(), [side as usize, side as usize]);
            // The last frame must paint that texture over the whole 32-point slot.
            let painted: Vec<egui::Rect> = harness
                .output()
                .shapes
                .iter()
                .filter_map(|clipped| match &clipped.shape {
                    egui::Shape::Mesh(mesh) if mesh.texture_id == loaded.id() => {
                        Some(mesh.calc_bounds())
                    }
                    _ => None,
                })
                .collect();
            assert_eq!(painted.len(), 1, "one mascot mesh at {ppp}x");
            assert_eq!(painted[0].size(), egui::Vec2::splat(SIDE));
        }
    }
}
