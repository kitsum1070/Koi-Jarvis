import { describe, expect, it } from 'vitest';
import contract from '@shared/client-contract.json';
import { TOOLS } from './registry';

describe('buddy tools', () => {
  it('offers exactly the tools Jarvis runs through /v1/buddy', () => {
    expect(TOOLS.map((t) => t.name).sort()).toEqual([...contract.buddyTools].sort());
  });
});
