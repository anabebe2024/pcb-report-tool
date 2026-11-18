import copy,unittest
from annotation_regions import reconcile,validate_group,material_tags


class RegionTests(unittest.TestCase):
    def fixture(self):
        items=[dict(item_id=str(n),category='metal',center=[50,(a+b)/2],material_extent=[a,b],
                    localization_lines=[[x,a,x,b] for x in range(40)],layer_number=None)
               for n,(a,b) in enumerate(((10,15),(44,50),(90,110)))]
        labels=[dict(text='40 um',annotated_um=40,numeric_confidence=90,dimension_line=[50,10,50,50]),
                dict(text='G1-1',label_index=1,bbox=[0,25,10,10])]
        return items,labels
    def test_dimension_unites_fragments_without_changing_source(self):
        items,labels=self.fixture();before=copy.deepcopy(items)
        merged,events=reconcile(items,labels,1,200)
        self.assertEqual(len(merged),2);self.assertEqual(merged[0]['material_extent'],[10,50])
        self.assertEqual(items,before);self.assertEqual(len(events),1)
    def test_different_layer_tags_and_total_thickness_cannot_merge(self):
        for mode in ('tags','total','anchors','unit','ends'):
            items,labels=self.fixture()
            if mode=='tags':labels.append(dict(label_index=3,bbox=[0,40,10,5]))
            if mode=='total':labels[0]['text']='total thickness 40 um'
            if mode=='anchors':items[0]['layer_number']=1;items[1]['layer_number']=2
            if mode=='unit':labels[0]['annotated_um']=None
            if mode=='ends':labels[0]['dimension_line']=[50,0,50,60]
            self.assertEqual(len(reconcile(items,labels,1,200)[0]),3,mode)

    def test_weak_material_ocr_does_not_block_an_accepted_dimension(self):
        for confidence,expected in ((24,'passed'),(95,'conflict')):
            result=dict(kind='image_stack',expected_layers=4,label_interpretation={'mode':'all_materials'},
                        layer_matching={'state':'passed','statistics_allowed':True},images=[dict(image_id='im',
                        items=[dict(item_id='m',category='metal',layer_number=1)],annotations=[
                        dict(text='40 um',annotated_um=40,bbox=[30,10,10,40],dimension_line=[50,10,50,50],assignment_status='accepted',owner_item_id='m'),
                        dict(text='G1-4',label_index=4,confidence=confidence,bbox=[0,25,10,10])])])
            validate_group(result)
            self.assertEqual(result['layer_matching']['state'],expected)
            self.assertEqual(result['layer_matching']['statistics_allowed'],confidence<60)

    def test_weak_exact_tag_requires_neighbor_support_and_impossible_index_is_ignored(self):
        tags=[dict(text='G1-1',label_index=1,confidence=42,bbox=[0,20,10,10]),
              dict(text='G1-2',label_index=2,confidence=88,bbox=[0,60,10,10]),
              dict(text='G1-130',label_index=130,confidence=65,bbox=[0,90,10,10])]
        self.assertEqual({a['label_index'] for a in material_tags(tags,15)},{1,2})
        self.assertEqual(material_tags(tags[:1],15),[])
