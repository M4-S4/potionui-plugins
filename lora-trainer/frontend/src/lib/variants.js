export const MAX_VARIANTS = 3;

export function itemVariants(item) {
	return item.variants ?? [];
}

export function cleanVariants(drafts) {
	return [...new Set(drafts.map((text) => text.trim()).filter(Boolean))];
}

export function variantsChanged(item, drafts) {
	return JSON.stringify(cleanVariants(drafts)) !== JSON.stringify(itemVariants(item));
}

export function canAddVariant(drafts) {
	return drafts.length < MAX_VARIANTS;
}
