import assert from 'node:assert/strict';
import test from 'node:test';
import { gateReason, getLocale, serverMessage, t } from '../index.ts';

test('English is the default in a new browser and outside the browser', () => {
    assert.equal(getLocale(), 'en');
    assert.equal(t('Sign in'), 'Sign in');
    assert.equal(serverMessage('Critical product failure: Projects'), 'Critical product failure: Projects');
});

test('Russian formats product messages and preserves embedded IDs and literal braces', (context) => {
    context.after(() => Reflect.deleteProperty(globalThis, 'document'));
    globalThis.document = { documentElement: { lang: 'ru' } };
    assert.equal(t('Sign in'), 'Войти');
    assert.equal(t('Project · {name}', { name: 'Projects {name}' }), 'Проект · Projects {name}');
    assert.equal(serverMessage('Critical product failure: Projects'), 'Критический сбой продукта: Projects');
    assert.equal(
        serverMessage('Ordinary scenario pass rate below fail threshold'),
        'Доля успешных обычных сценариев ниже порога FAIL',
    );
    assert.equal(gateReason('Summary'), 'Summary');
    assert.equal(serverMessage('Enter name with at most 255 characters.'), 'Введите название длиной до 255 символов.');
    assert.equal(serverMessage('error from an external API'), 'error from an external API');
    document.documentElement.lang = 'fr';
    assert.equal(getLocale(), 'en');
});
