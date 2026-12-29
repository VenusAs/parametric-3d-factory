"use client";

import { useRef } from "react";
import Image from "next/image";
import { ChevronDown, FileImage, ImagePlus, X } from "lucide-react";
import { referenceViews } from "@/lib/types";
import type { Factory } from "@/lib/useFactory";

export function ReferencePhotos({
  photos,
  disabled,
  length,
}: {
  photos: Factory["photos"];
  disabled: boolean;
  length: number;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const busy = disabled || !!photos.progress;
  return (
    <>
      <div className="prompt-tools">
        <input
          ref={picker}
          multiple
          hidden
          type="file"
          accept="image/png,image/jpeg,image/webp"
          aria-label="选择参考图文件"
          disabled={busy}
          onChange={(event) => {
            void photos.add(Array.from(event.target.files ?? []));
            event.target.value = "";
          }}
        />
        <button
          type="button"
          className="photo-add"
          disabled={busy || photos.items.length >= 3}
          title="JPG、PNG、WebP，单张不超过 12 MB。也可粘贴或拖入图片。"
          onClick={() => picker.current?.click()}
        >
          <ImagePlus size={15} /> 添加参考图
          <span>{photos.items.length}/3</span>
        </button>
        <span className="char-count">{length} / 2000</span>
      </div>
      {photos.items.length > 0 && (
        <div className="photo-row">
          {photos.items.map((item, i) => (
            <div className="photo-item" key={item.id}>
              <Image
                unoptimized
                src={"data:image/jpeg;base64," + item.data}
                width={item.width}
                height={item.height}
                alt={"参考图 " + (i + 1)}
              />
              <button
                className="photo-remove"
                type="button"
                aria-label={"移除参考图 " + (i + 1)}
                disabled={busy}
                onClick={() => photos.remove(item.id)}
              >
                <X size={13} />
              </button>
              <label>
                <select
                  aria-label={"参考图 " + (i + 1) + " 的视角"}
                  disabled={busy}
                  value={item.view}
                  onChange={(event) => {
                    const view = referenceViews.find((v) => v === event.target.value);
                    if (view) photos.label(item.id, view);
                  }}
                >
                  {referenceViews.map((v) => (
                    <option key={v} value={v}>
                      {v === "未指定" ? "视角" : v}
                    </option>
                  ))}
                </select>
                <ChevronDown size={12} aria-hidden="true" />
              </label>
            </div>
          ))}
        </div>
      )}
      {photos.progress && (
        <p className="photo-status" role="status">
          <FileImage size={14} />
          {photos.progress}
        </p>
      )}
      {photos.error && (
        <p className="photo-status" role="alert">
          {photos.error}
        </p>
      )}
    </>
  );
}
