/** Immediate cue only. Final risk uses the kernel's sampled thickness via dfm.strength. */
export function thinLoadConflict(prompt: string): boolean {
  const normalized = prompt.normalize("NFKC").toLowerCase();
  const text = normalized.replace(
    /(?:不需要|无需|不用|不|非)(?:能|用来)?(?:承重|负重|挂重物|承载|挂载|承受载荷)|non[- ]?load[- ]?bearing/g,
    "",
  );
  const hook = text === normalized && /挂钩|吊钩|\bhooks?\b/.test(text);
  if (
    !hook &&
    !/(挂重|吊重|挂载|重物|重载|承重|承载|负重|负载|载荷|挂(?:住|上|起|着)?\s*\d|承受\s*\d+\s*(?:n\b|牛顿)|heavy|load[- ]?bearing|support\s+(?:a\s+)?\d|hold\s+\d)/.test(
      text,
    ) &&
    !/(?:挂|吊|扛|承|hold|carry|load|support).*\d\s*(kg|千克|公斤|克|g\b)/.test(text)
  )
    return false;
  if (
    /(薄如(?:蝉翼|纸)|蝉翼般|纸片般|薄得像(?:蝉翼|纸)|超薄|极薄|薄壁|尽量薄|越薄越好|很薄|轻薄|paper[- ]?thin|ultra[- ]?thin|thin[- ]?wall|as thin as)/.test(
      text,
    )
  )
    return true;
  for (const match of text.matchAll(/(\d+(?:\.\d+)?|\.\d+)\s*(mm|毫米|cm|厘米|m|米|英寸|inch)/g)) {
    const unit = match[2];
    const mm =
      Number(match[1]) *
      (/cm|厘米/.test(unit) ? 10 : /^(m|米)$/.test(unit) ? 1000 : /英寸|inch/.test(unit) ? 25.4 : 1);
    const before = text.slice(0, match.index).trimEnd();
    const after = text.slice(match.index + match[0].length).trimStart();
    const limit = before.match(
      /(?:厚度?|壁厚|thickness|wall)\s*(约为|至少|为|约|是|=|:|小于|低于|不足|不超过|至多|最多|less than|under|below|<=?|≤)?$/,
    );
    if (mm === 1.2 && limit?.[1] && /^(小于|低于|不足|less than|under|below|<)$/.test(limit[1]))
      return true;
    if (mm > 0 && mm < 1.2 && (limit || /^(?:的)?(?:厚|薄|thick|wall)/.test(after))) return true;
  }
  return false;
}
