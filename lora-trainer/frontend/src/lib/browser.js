import { confirm, openImagePicker, toast } from './host.js';
import { createSampleImages } from './media.js';
import { createPoller } from './poller.js';

const TIMERS = { set: (callback, delay) => setTimeout(callback, delay), clear: (id) => clearTimeout(id) };
const URLS = { create: (blob) => URL.createObjectURL(blob), revoke: (url) => URL.revokeObjectURL(url) };
const host = () => window.__potionui;

export const tell = (level, message) => toast(host(), level, message);
export const fail = (error) => tell('error', error.message);
export const ask = (options) => confirm(host(), options);
export const pickImages = (options) => openImagePicker(host(), document, options);
export const pollEvery = (delay, step) => createPoller(step, TIMERS, delay);
export const sampleImages = (fetchSample) => createSampleImages(fetchSample, URLS);

export function localStore() {
	try {
		return window.localStorage;
	} catch {
		return null;
	}
}
