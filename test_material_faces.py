"""Independent interfaces, occlusion and duplicate import regressions."""
import unittest
from contour_metrology import prepare_contour_image,extract_contours
from material_faces import observed_faces,paired_faces
from slice_vision import vision_modules,copper_mask


class IndependentFaceTests(unittest.TestCase):
    def test_cropped_face_does_not_destroy_opposite_face(self):
        _,np=vision_modules();image=np.full((160,260,3),35,np.uint8)
        image[:40,:]=[60,180,230]
        seed={'lines':[[x,0,x,40] for x in range(20,240,4)]}
        mask,hidden=copper_mask(image,False)
        faces=observed_faces(image,seed,'x',[20,0,240,160],prepare_contour_image(image,hidden))
        self.assertTrue(all(s=='frame_clipped' for s in faces['upper_validity']))
        self.assertTrue(all(s=='valid' for s in faces['lower_validity']))
        self.assertTrue(all(abs(v-39.5)<=1 for v in faces['lower']))
        pairs=paired_faces(faces,{'positions':[],'validity':[]})
        self.assertNotIn('valid',pairs['validity'])

    def test_real_gap_and_annotation_do_not_create_faces(self):
        _,np=vision_modules();image=np.full((160,400,3),35,np.uint8)
        image[40:70,:]=[60,180,230];image[40:70,150:250]=35
        image[30:80,80:100]=[255,0,0]
        seed={'lines':[[x,40,x,70] for x in list(range(20,75,4))+list(range(270,380,4))]}
        mask,hidden=copper_mask(image,False)
        faces=observed_faces(image,seed,'x',[20,0,380,160],prepare_contour_image(image,hidden))
        pairs=paired_faces(faces,{'positions':[],'validity':[]})
        for t,state in zip(pairs['positions'],pairs['validity']):
            if 160<=t<=240 or 85<=t<=95:self.assertNotEqual(state,'valid')

    def test_sparse_bright_substrate_grains_cannot_approve_wide_envelope(self):
        _,np=vision_modules();image=np.full((180,500,3),[55,75,90],np.uint8)
        image[70:100,:]=[60,180,230]
        for x in range(20,470,30):image[50:70,x:x+4]=[60,180,230]
        mask,hidden=copper_mask(image,False)
        seed={'lines':[[x,70,x,100] for x in range(20,480,5)]}
        result=extract_contours(image,mask,hidden,seed,'x',roi=[20,0,480,180])
        support=result['edge_extraction']['interface_support']
        self.assertLess(support['normal_envelope'],.6)
        self.assertFalse(result['edge_extraction']['chromatic_support']['enabled'])

