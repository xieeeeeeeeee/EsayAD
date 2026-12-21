import json
import tempfile
import unittest
from pathlib import Path

from assistant.catalog import Catalog, ServiceError


MISSING = {'success': False, 'code': 404, 'message': 'Component not found'}
PRODUCT = {'success': True, 'code': 200, 'result': {'productList': [
    {'code': 'C56390102', 'model': '1206L050/33J', 'brandName': 'JDTfuse',
     'name': '33V 500MA 1206贴片自恢复保险丝', 'standard': '1206',
     'hasDevice': '', 'device_info': None}]}}


class CatalogAvailabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name)
        self.good = json.loads((Path(__file__).parent / 'fixtures/C25804.json').read_text(encoding='utf-8'))

    def test_existing_product_without_model_still_appears_in_exact_search(self):
        def transport(url, payload=None):
            return PRODUCT if '/eda/product/search' in url else MISSING
        client = Catalog(self.cache, transport=transport)
        page = client.search('c56390102')
        self.assertEqual(page.total, 1)
        part = page.parts[0]
        self.assertEqual((part.lcsc, part.model, part.package), ('C56390102', '1206L050/33J', '1206'))
        self.assertIs(part.has_model, False)
        with self.assertRaisesRegex(ServiceError, '尚未提供.*EDA 模型'):
            client.component(part.lcsc)
        self.assertFalse((self.cache / 'C56390102.json').exists())

    def test_chinese_standard_library_can_supply_model_missing_from_global_library(self):
        def transport(url, payload=None):
            if url.startswith('https://lceda.cn/'):
                return self.good
            return MISSING
        client = Catalog(self.cache, transport=transport)
        self.assertEqual(client.component('C25804')['title'], '0603WAF1002T5E')
        self.assertTrue((self.cache / 'C25804.json').exists())

    def test_pro_only_model_is_distinguished_from_no_model(self):
        def transport(url, payload=None):
            if '/eda/product/search' not in url:
                return MISSING
            item = {**PRODUCT['result']['productList'][0], 'hasDevice': 'device-id'}
            return {'success': True, 'code': 200, 'result': {'productList': [item]}}
        client = Catalog(self.cache, transport=transport)
        self.assertIs(client.search('C56390102').parts[0].has_model, True)
        with self.assertRaisesRegex(ServiceError, '专业版.*标准版'):
            client.component('C56390102')

    def test_service_error_is_not_reported_as_absent_model(self):
        client = Catalog(self.cache, transport=lambda *args: {'success': False, 'code': 503, 'message': 'busy'})
        with self.assertRaisesRegex(ServiceError, '服务.*busy'):
            client.component('C56390102')

    def test_exact_lookup_does_not_substitute_similar_product(self):
        def transport(url, payload=None):
            return PRODUCT if '/eda/product/search' in url else MISSING
        client = Catalog(self.cache, transport=transport)
        self.assertEqual(client.search('C56390103').parts, [])
        self.assertFalse((self.cache / 'C56390103.json').exists())

    def test_incomplete_model_is_retried_and_only_complete_model_cached(self):
        incomplete = {'success': True, 'code': 0, 'result': {**self.good['result'], 'packageDetail': None}}
        calls = []
        def transport(url, payload=None):
            calls.append(url)
            return incomplete if url.startswith('https://easyeda.com/') else self.good
        client = Catalog(self.cache, transport=transport)
        model = client.component('C25804')
        self.assertEqual(model, self.good['result'])
        self.assertEqual(len(calls), 2)
        self.assertEqual(client.component('C25804'), model)
        self.assertEqual(len(calls), 2)

    def test_model_status_checks_both_regional_product_catalogs(self):
        def transport(url, payload=None):
            if '/eda/product/search' not in url:
                return MISSING
            if 'pro.lceda.cn' in url:
                return PRODUCT
            item = {**PRODUCT['result']['productList'][0], 'hasDevice': 'device-id'}
            return {'success': True, 'result': {'productList': [item]}}
        client = Catalog(self.cache, transport=transport)
        with self.assertRaisesRegex(ServiceError, '专业版.*标准版'):
            client.component('C56390102')

    def test_exact_search_remains_available_during_model_service_failure(self):
        def transport(url, payload=None):
            if '/eda/product/search' in url:
                return PRODUCT
            raise ServiceError('标准版服务暂时不可用')
        client = Catalog(self.cache, transport=transport)
        part = client.search('C56390102').parts[0]
        self.assertEqual(part.model, '1206L050/33J')
        self.assertIsNone(part.has_model)
        with self.assertRaisesRegex(ServiceError, '服务'):
            client.component('C56390102')
