use crate::frame::Frame;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct LetterboxTransform {
    pub scale: f32,
    pub pad_x: f32,
    pub pad_y: f32,
    pub orig_width: u32,
    pub orig_height: u32,
    pub target_width: u32,
    pub target_height: u32,
}

#[derive(Debug, Clone)]
pub struct PreprocessedInput {
    pub tensor_nchw: Vec<f32>,
    pub transform: LetterboxTransform,
}

pub fn preprocess_frame(
    frame: &Frame,
    target_width: u32,
    target_height: u32,
    is_bgr: bool,
) -> Result<PreprocessedInput, String> {
    if !frame.is_valid() {
        return Err("Frame tidak valid (dimensi atau panjang buffer tidak cocok)".into());
    }
    if frame.channels != 3 {
        return Err("Preprocessing YOLO membutuhkan 3 channel (RGB/BGR)".into());
    }
    if target_width == 0 || target_height == 0 {
        return Err("Target dimensi input model tidak boleh nol".into());
    }

    let orig_w = frame.width as usize;
    let orig_h = frame.height as usize;
    let dst_w = target_width as usize;
    let dst_h = target_height as usize;

    let scale = (dst_w as f32 / orig_w as f32).min(dst_h as f32 / orig_h as f32);
    let new_w = (orig_w as f32 * scale).round() as usize;
    let new_h = (orig_h as f32 * scale).round() as usize;

    let pad_left = ((dst_w - new_w) as f32 / 2.0).floor() as usize;
    let pad_top = ((dst_h - new_h) as f32 / 2.0).floor() as usize;

    let pad_val = 114.0 / 255.0;
    let channel_size = dst_w * dst_h;
    let mut tensor_nchw = vec![pad_val; 3 * channel_size];

    for dst_y in 0..new_h {
        let src_y = ((dst_y as f32 / scale).floor() as usize).min(orig_h - 1);
        let out_y = dst_y + pad_top;
        if out_y >= dst_h {
            continue;
        }

        for dst_x in 0..new_w {
            let src_x = ((dst_x as f32 / scale).floor() as usize).min(orig_w - 1);
            let out_x = dst_x + pad_left;
            if out_x >= dst_w {
                continue;
            }

            let src_idx = (src_y * orig_w + src_x) * 3;
            let (r, g, b) = if is_bgr {
                (frame.data[src_idx + 2], frame.data[src_idx + 1], frame.data[src_idx])
            } else {
                (frame.data[src_idx], frame.data[src_idx + 1], frame.data[src_idx + 2])
            };

            let dst_pixel_idx = out_y * dst_w + out_x;
            tensor_nchw[dst_pixel_idx] = r as f32 / 255.0;
            tensor_nchw[channel_size + dst_pixel_idx] = g as f32 / 255.0;
            tensor_nchw[2 * channel_size + dst_pixel_idx] = b as f32 / 255.0;
        }
    }

    Ok(PreprocessedInput {
        tensor_nchw,
        transform: LetterboxTransform {
            scale,
            pad_x: pad_left as f32,
            pad_y: pad_top as f32,
            orig_width: frame.width,
            orig_height: frame.height,
            target_width,
            target_height,
        },
    })
}
