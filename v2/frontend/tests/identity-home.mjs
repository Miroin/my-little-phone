import assert from 'node:assert/strict';
import {createDefaultHome,migrateHomeState} from '../src/home/model.ts';
const old=createDefaultHome(); delete old.identityVersion;
old.members.shenyan.name='沈砚';old.members.chenyu.name='保留的用户';old.pets.abi.mood=51;old.furniture.living.push('custom-chair');old.wardrobe.selected.chenyu.outfit='用户的衣服';
const migrated=migrateHomeState(old);
assert.equal(migrated.members.shenyan.name,'未命名');assert.equal(migrated.members.chenyu.name,'保留的用户');assert.equal(migrated.pets.abi.mood,51);assert.ok(migrated.furniture.living.includes('custom-chair'));assert.equal(migrated.wardrobe.selected.chenyu.outfit,'用户的衣服');assert.equal(migrated.wardrobe.outfits.shenyan.length,0);
const again=migrateHomeState(migrated);assert.deepEqual(again,migrated);
console.log('Home identity migration preserves user, pets, furniture and saved state.');
