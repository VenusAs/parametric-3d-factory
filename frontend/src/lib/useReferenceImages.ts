"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Photo } from "./types";

export type LocalPhoto = Photo & { id: string; width: number; height: number };

function pictureDimensions(bytes: DataView): [number, number] {
  // Check dimensions before decoding a potentially huge camera or pasted image.
  if (bytes.byteLength < 32) throw new Error("图片文件不完整。");
  if (bytes.getUint32(0) === 0x89504e47 && bytes.getUint32(4) === 0x0d0a1a0a)
    return [bytes.getUint32(16), bytes.getUint32(20)];
  if (bytes.getUint16(0) === 0xffd8) {
    let i = 2;
    while (i + 9 <= bytes.byteLength && bytes.getUint8(i) === 0xff) {
      const marker = bytes.getUint8(i + 1);
      if (marker === 0xff) {
        i++;
        continue;
      }
      if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker))
        return [bytes.getUint16(i + 7), bytes.getUint16(i + 5)];
      if (marker === 0xda || marker === 0xd9) break;
      i += 2 + bytes.getUint16(i + 2);
    }
  }
  if (bytes.getUint32(0) === 0x52494646 && bytes.getUint32(8) === 0x57454250) {
    switch (bytes.getUint32(12)) {
      case 0x56503858:
        if (bytes.getUint8(20) & 2) throw new Error("请提供静态图片。");
        return [1 + (bytes.getUint32(24, true) & 0xffffff), 1 + (bytes.getUint32(27, true) & 0xffffff)];
      case 0x56503820:
        return [bytes.getUint16(26, true) & 0x3fff, bytes.getUint16(28, true) & 0x3fff];
      case 0x5650384c: {
        const packed = bytes.getUint32(21, true);
        return [1 + (packed & 0x3fff), 1 + ((packed >>> 14) & 0x3fff)];
      }
    }
  }
  throw new Error("无法识别图片，请用 JPG、PNG 或静态 WebP。");
}

export async function preparePhoto(file: File, id: string): Promise<LocalPhoto> {
  if (file.size > 12 * 1024 * 1024) throw new Error("单张图片请控制在 12 MB 以内。");
  const [w, h] = pictureDimensions(new DataView(await file.slice(0, 1024 * 1024).arrayBuffer()));
  if (w * h > 48_000_000 || Math.min(w, h) < 24 || Math.max(w, h) / Math.min(w, h) > 50)
    throw new Error("图片尺寸不合适，请裁出零件区域，最多 4800 万像素。");
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" }).catch(() => {
    throw new Error("图片解码失败，请尝试换一张清晰的图片。");
  });
  const canvas = document.createElement("canvas");
  try {
    for (const [size, quality] of [
      [1600, 0.91],
      [1440, 0.83],
      [1200, 0.78],
      [960, 0.73],
    ]) {
      const factor = Math.min(1, size / Math.max(bitmap.width, bitmap.height));
      canvas.width = Math.round(bitmap.width * factor);
      canvas.height = Math.round(bitmap.height * factor);
      if (Math.min(canvas.width, canvas.height) < 24) break;
      const ctx = canvas.getContext("2d", { alpha: false });
      if (!ctx) throw new Error("浏览器无法压缩图片。");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", quality));
      if (!blob || blob.size > 768 * 1024) continue;
      const data = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = () => reject(new Error("图片读取失败。"));
        reader.onload = () => resolve(String(reader.result).split(",")[1]);
        reader.readAsDataURL(blob);
      });
      return { id, data, width: canvas.width, height: canvas.height, view: "未指定" };
    }
    throw new Error("图片过于复杂，请裁剪背景后重试。");
  } finally {
    bitmap.close();
    canvas.width = canvas.height = 0;
  }
}

export function useReferenceImages() {
  const [items, setItems] = useState<LocalPhoto[]>([]);
  const [error, setError] = useState("");
  const [progress, setProgress] = useState("");
  const ticket = useRef(0);
  const lock = useRef(false);
  const count = useRef(0);

  const clear = useCallback(() => {
    ticket.current++;
    lock.current = false;
    setItems([]);
    setError("");
    setProgress("");
  }, []);
  useEffect(
    () => () => {
      ticket.current++;
    },
    [],
  );

  async function add(files: File[]) {
    if (!files.length || lock.current) return;
    setError("");
    if (items.length + files.length > 3) {
      setError("最多 3 张参考图，请先移除多余图片。");
      return;
    }
    const round = ++ticket.current;
    lock.current = true;
    try {
      const batch: LocalPhoto[] = [];
      for (const file of files) {
        setProgress("本地处理参考图 " + (batch.length + 1) + " / " + files.length);
        const image = await preparePhoto(file, String(++count.current));
        if (round !== ticket.current) return;
        if ([...items, ...batch].some((previous) => previous.data === image.data))
          throw new Error("这张图片已添加，请换一个角度。");
        batch.push(image);
      }
      setItems((previous) => [...previous, ...batch]);
    } catch (e) {
      if (round === ticket.current) setError(e instanceof Error ? e.message : "图片处理失败。");
    } finally {
      if (round === ticket.current) {
        lock.current = false;
        setProgress("");
      }
    }
  }
  return {
    items,
    add,
    clear,
    error,
    progress,
    locked: () => lock.current,
    remove(id: string) {
      setItems((previous) => previous.filter((item) => item.id !== id));
      setError("");
    },
    label(id: string, view: Photo["view"]) {
      setItems((previous) => previous.map((item) => (item.id === id ? { ...item, view } : item)));
    },
  };
}
