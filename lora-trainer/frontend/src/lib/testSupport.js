export const PROMPTS = ['ann woman, smiling', 'ann woman, profile', 'ann woman, full body'];
export const listed = (step, index) => ({ path: `samples/${String(step).padStart(6, '0')}-${index}.png`, prompt_index: index, seed: index + 1 });
export const checkpoint = (id, step, fields) => ({ id, step, identity_score: null, samples: null, ...fields });
export const answer = (checkpoints, fields) => ({ id: 'r1', state: 'selecting', chosen_checkpoint_id: null, config: { samples: { prompts: PROMPTS } }, checkpoints, load_test: null, ...fields });
export const merged = (id, steps, fields) => checkpoint(id, steps.at(-1), { merged_steps: steps, ...fields });
export const drawing = (fields) => ({ checkpoint_id: 'm1', status: 'running', done: 0, total: null, message: '', ...fields });
