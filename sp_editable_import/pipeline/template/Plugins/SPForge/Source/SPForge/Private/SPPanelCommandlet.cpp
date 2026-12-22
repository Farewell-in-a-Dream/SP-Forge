#include "SPPanelCommandlet.h"
#include "SPSettings.h"
#include "Modules/ModuleManager.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Animation/AnimBlueprint.h"
#include "Animation/AnimBlueprintGeneratedClass.h"
#include "Animation/AnimInstance.h"
#include "Animation/AnimNode_LinkedInputPose.h"
#include "AnimGraphNode_Root.h"
#include "AnimGraphNode_AnimDynamics.h"
#include "AnimGraphNode_ModifyBone.h"
#include "AnimGraphNode_ApplyLimits.h"
#include "AnimGraphNode_LocalToComponentSpace.h"
#include "AnimGraphNode_ComponentToLocalSpace.h"
#include "AnimGraphNode_LinkedInputPose.h"
#include "AnimGraphNode_LinkedAnimGraph.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetBlueprintLibrary.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Factories/AnimBlueprintFactory.h"
#include "GameFramework/PlayerController.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Kismet/GameplayStatics.h"
#include "Kismet/KismetMathLibrary.h"
#include "K2Node_CallFunction.h"
#include "K2Node_CallArrayFunction.h"
#include "K2Node_GetArrayItem.h"
#include "K2Node_ExecutionSequence.h"
#include "Kismet/KismetArrayLibrary.h"
#include "K2Node_IfThenElse.h"
#include "K2Node_Event.h"
#include "K2Node_VariableGet.h"
#include "K2Node_VariableSet.h"
#include "K2Node_ClassDynamicCast.h"
#include "K2Node_LoadAsset.h"
#include "EdGraph/EdGraph.h"
#include "EdGraphSchema_K2.h"
#include "UObject/SavePackage.h"
#include "Misc/PackageName.h"
#include "HAL/FileManager.h"
#include "Misc/Paths.h"
IMPLEMENT_MODULE(FDefaultModuleImpl, SPForge)

UEdGraphPin* SPFollowTarget(UEdGraph*,UEdGraphPin*,UEdGraphPin*&);
UClass* SPBuildPanel();
bool SPBuildDisk(UClass*);
namespace SPF
{
using K=UEdGraphSchema_K2;
bool Good=true;
bool Save(UObject* Obj){
    UPackage* P=Obj->GetOutermost();
    FString Fn=FPackageName::LongPackageNameToFilename(P->GetName(),FPackageName::GetAssetPackageExtension());
    IFileManager::Get().MakeDirectory(*FPaths::GetPath(Fn),true);
    FSavePackageArgs Args;
    Args.TopLevelFlags=RF_Standalone|RF_Public;
    Obj->MarkPackageDirty();
    return UPackage::SavePackage(P,Obj,*Fn,Args);
}
template<class T,class F>
T* New(UEdGraph* G,int X,int Y,F Init){
    FGraphNodeCreator<T> Creator(*G);
    T* N=Creator.CreateNode(false);
    N->NodePosX=X; N->NodePosY=Y;
    Init(N);
    Creator.Finalize();
    return N;
}
UEdGraphPin* Pin(UEdGraphNode* N,FName Name,EEdGraphPinDirection Dir=EGPD_Input){
    UEdGraphPin* P=N?N->FindPin(Name,Dir):nullptr;
    if(!P){
        Good=false;
        UE_LOG(LogTemp,Error,TEXT("SP_PANEL missing %s on %s"),*Name.ToString(),*GetNameSafe(N));
        if(N)for(auto* Q:N->Pins) UE_LOG(LogTemp,Display,TEXT("SP_PANEL   pin %s (%d)"),*Q->PinName.ToString(),(int)Q->Direction);
    }
    return P;
}
void Link(UEdGraphPin* A,UEdGraphPin* B){
    if(!A||!B||!A->GetOwningNode()->GetSchema()->TryCreateConnection(A,B)){
        Good=false;
        UE_LOG(LogTemp,Error,TEXT("SP_PANEL link rejected from %s to %s"),A?*A->PinName.ToString():TEXT("null"),B?*B->PinName.ToString():TEXT("null"));
    }
}
UEdGraphPin* Pose(UEdGraphNode* N,EEdGraphPinDirection Dir){
    for(auto* P:N->Pins)if(P->Direction==Dir && P->PinType.PinCategory==K::PC_Struct && P->PinType.PinSubCategoryObject==FPoseLink::StaticStruct())return P;
    UE_LOG(LogTemp,Error,TEXT("SP_PANEL pose pin missing: %s"),*N->GetName());
    for(auto* P:N->Pins) UE_LOG(LogTemp,Display,TEXT("SP_PANEL candidate %s %s"),*P->PinName.ToString(),*GetNameSafe(P->PinType.PinSubCategoryObject.Get()));
    return nullptr;
}
bool Compile(UBlueprint* BP){
    FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(BP);
    FKismetEditorUtilities::CompileBlueprint(BP,EBlueprintCompileOptions::SkipGarbageCollection);
    return Good && BP->Status!=BS_Error && BP->GeneratedClass;
}
UEdGraphPin* ComponentPose(UEdGraphNode* Node,EEdGraphPinDirection D){
    for(auto* P:Node->Pins)if(P->Direction==D && P->PinType.PinCategory==K::PC_Struct &&
        P->PinType.PinSubCategoryObject==FComponentSpacePoseLink::StaticStruct())return P;
    UE_LOG(LogTemp,Error,TEXT("SP_PHYS no component pose %s"),*Node->GetName());Good=false;
    return nullptr;
}

UEdGraphPin* AddSecondary(UEdGraph* AG,UEdGraphPin* In,USkeletalMesh* Mesh){
    const auto& Chains=SPSettings().Dynamics;
    const FReferenceSkeleton& Ref=Mesh->GetRefSkeleton();
    int X=0;
    auto* ToComponent=New<UAnimGraphNode_LocalToComponentSpace>(AG,X,0,[](auto*){});
    Link(In,Pose(ToComponent,EGPD_Input));
    auto* Current=ComponentPose(ToComponent,EGPD_Output);
    for(const FSPChain& C:Chains){
        int Parent=Ref.FindBoneIndex(C.Parent);
        if(Parent==INDEX_NONE)return nullptr;
        for(const FName& Name:C.Bones){
            int Found=Ref.FindBoneIndex(Name);
            if(Found==INDEX_NONE || Ref.GetParentIndex(Found)!=Parent){
                UE_LOG(LogTemp,Error,TEXT("SP_PHYS missing or incorrectly parented bone %s"),*Name.ToString());
                return nullptr;
            }
            Parent=Found;
        }
          // Compute offsets from the imported UE ref pose, including FBX bone axes.
          // These are native per-bone sphere limits, with no component or Chaos body.
          TArray<FAnimPhysSphericalLimit> Limits;
          for(const auto& Sphere:C.Spheres){
              int32 Driver=Ref.FindBoneIndex(Sphere.Driver);
              if(Driver==INDEX_NONE || Chains.ContainsByPredicate([&](const auto& D){return D.Bones.Contains(Sphere.Driver);}))return nullptr;
              FTransform Rest=Ref.GetRefBonePose()[Driver];
              while((Driver=Ref.GetParentIndex(Driver))!=INDEX_NONE)Rest*=Ref.GetRefBonePose()[Driver];
              auto& L=Limits.AddDefaulted_GetRef();
              L.LimitType=ESphericalLimitType::Outer;
              L.DrivingBone.BoneName=Sphere.Driver;
              L.SphereLocalOffset=Rest.InverseTransformPosition(Sphere.RestCenter);
              L.LimitRadius=Sphere.Radius;
              if(L.SphereLocalOffset.ContainsNaN())return nullptr;
          }
        // Evaluate parent to tip in component space. Each pivot follows its
        // already evaluated parent; never solve the whole chain as one stiff island.
        for(int I=0;I<C.Bones.Num();++I){
        X+=380;
        auto* Dyn=New<UAnimGraphNode_AnimDynamics>(AG,X,0,[&](auto* GraphNode){
            FAnimNode_AnimDynamics& N=GraphNode->Node;
            N.BoundBone.BoneName=C.Bones[I];
            N.ChainEnd.BoneName=C.Bones[I];
            N.bChain=false;
            N.bUsePlanarLimit=false;
            N.bUseSphericalLimits=!Limits.IsEmpty();
            N.SphericalLimits=Limits;
            N.bOverrideAngularDamping=N.bOverrideLinearDamping=true;
            N.AngularDampingOverride=N.LinearDampingOverride=C.SolverDamping();
            N.bAngularSpring=C.Stiffness>0.f;
            N.AngularSpringConstant=C.Stiffness;
            N.bEnableWind=C.Wind>0.f;N.WindScale=C.Wind;
            N.GravityScale=C.Gravity;N.Alpha=C.Alpha;
            N.ComponentLinearAccScale=FVector(0.45);
            N.ComponentAppliedLinearAccClamp=FVector(1150.);
            N.NumSolverIterationsPreUpdate=8;N.NumSolverIterationsPostUpdate=3;
            N.PhysicsBodyDefinitions.Reset(1);
            {
                FAnimPhysBodyDefinition& Body=N.PhysicsBodyDefinitions.AddDefaulted_GetRef();
                Body.BoundBone.BoneName=C.Bones[I];
                if(!Limits.IsEmpty() && C.ContactRadius>0.f){
                    Body.CollisionType=AnimPhysCollisionType::CustomSphere;
                    Body.SphereCollisionRadius=C.ContactRadius;
                }
                // The exporter retains Blender's local +Y, reflected into UE's -Y.
                // For an interior segment use the actual child location in local space.
                FVector End(0.,-C.Lengths[I],0.);
                if(I+1<C.Bones.Num()){
                    const auto& Child=Ref.GetRefBonePose()[Ref.FindBoneIndex(C.Bones[I+1])];
                    if(!Child.GetTranslation().IsNearlyZero())End=Child.GetTranslation();
                }
                Body.LocalJointOffset=End*0.36;
                const double Width=FMath::Max(C.Radius*2.,End.Size()*0.7);
                Body.BoxExtents=FVector(Width,End.Size(),Width);
                auto& Limit=Body.ConstraintSetup;
                Limit.bLinearFullyLocked=true;
                Limit.AngularConstraintType=AnimPhysAngularConstraintType::Angular;
                Limit.TwistAxis=AnimPhysTwistAxis::AxisY;
                Limit.AngularLimitsMax=FVector(C.Angle,C.Angle*0.25f,C.Angle);
                Limit.AngularLimitsMin=-Limit.AngularLimitsMax;
                Limit.AngularTargetAxis=AnimPhysTwistAxis::AxisY;
                Limit.AngularTarget=FVector(0.,1.,0.);
            }
        });
        Link(Current,ComponentPose(Dyn,EGPD_Input));
        Current=ComponentPose(Dyn,EGPD_Output);
        // Keep authored pivots exact even during a hitch. Simulate orientation,
        // restore parent-local translation, and limit the swing before it is
        // passed to the next segment. All nodes are stock UE 5.4 types.
        X+=280;
        const FVector Rest=Ref.GetRefBonePose()[Ref.FindBoneIndex(C.Bones[I])].GetTranslation();
        auto* Mount=New<UAnimGraphNode_ModifyBone>(AG,X,0,[&](auto* G){
            G->Node.BoneToModify.BoneName=C.Bones[I];
            G->Node.TranslationMode=BMM_Replace;
            G->Node.TranslationSpace=BCS_ParentBoneSpace;
            G->Node.Translation=Rest;
        });
        if(auto* Translation=Mount->FindPin(TEXT("Translation"),EGPD_Input)){
            GetDefault<K>()->TrySetDefaultValue(*Translation,FString::Printf(TEXT("%.9f,%.9f,%.9f"),Rest.X,Rest.Y,Rest.Z));
        }
        Link(Current,ComponentPose(Mount,EGPD_Input));
        Current=ComponentPose(Mount,EGPD_Output);
        X+=280;
        auto* Range=New<UAnimGraphNode_ApplyLimits>(AG,X,0,[&](auto* G){
            G->Node.AngularRangeLimits.Reset();
            auto& Limit=G->Node.AngularRangeLimits.AddDefaulted_GetRef();
            Limit.Bone.BoneName=C.Bones[I];
            Limit.LimitMax=FVector(C.Angle,C.Angle*0.25f,C.Angle);
            Limit.LimitMin=-Limit.LimitMax;
            G->Node.AngularOffsets.SetNumZeroed(1);
        });
        Link(Current,ComponentPose(Range,EGPD_Input));
        Current=ComponentPose(Range,EGPD_Output);
        }
        UE_LOG(LogTemp,Display,TEXT("SP_PHYS inserted %s under %s segments=%d"),*C.Bones[0].ToString(),*C.Parent.ToString(),C.Bones.Num());
    }
    auto* ToLocal=New<UAnimGraphNode_ComponentToLocalSpace>(AG,X+380,0,[](auto*){});
    Link(Current,ComponentPose(ToLocal,EGPD_Input));
    return Pose(ToLocal,EGPD_Output);
}

bool MakePose(UAnimBlueprint* BP,UClass* Source,USkeletalMesh* Mesh=nullptr){
    UEdGraph* AG=nullptr;
    UAnimGraphNode_Root* Root=nullptr;
    for(UEdGraph* G:BP->FunctionGraphs){
        if(!G||G->GetFName()!=FName(TEXT("AnimGraph")))continue;
        for(UEdGraphNode* N:G->Nodes)if(auto* R=Cast<UAnimGraphNode_Root>(N)){Root=R;AG=G;break;}
    }
    if(!AG||!Root){UE_LOG(LogTemp,Error,TEXT("SP_PANEL missing AnimGraph root"));return false;}
    if(!Source && !Mesh){
        for(UEdGraphNode* N:AG->Nodes)if(Cast<UAnimGraphNode_LinkedInputPose>(N))return true;
    }
    auto* Input=New<UAnimGraphNode_LinkedInputPose>(AG,-720,0,[](auto* Node){Node->Node.Name=FAnimNode_LinkedInputPose::DefaultInputPoseName;});
    UEdGraphPin* Out=Pose(Input,EGPD_Output);
    if(Source){
        auto* Linked=New<UAnimGraphNode_LinkedAnimGraph>(AG,-360,0,[&](auto* Node){
            Node->Node.InstanceClass=Source;
            // Same member reference assigned by the UE 5.4 AnimGraph asset spawner.
            FStructProperty* Property=FindFProperty<FStructProperty>(Node->GetClass(),TEXT("FunctionReference"));
            if(!Property){ Good=false;return; }
            Property->ContainerPtrToValuePtr<FMemberReference>(Node)->SetExternalMember(K::GN_AnimGraph,Source);
        });
        Link(Out,Pose(Linked,EGPD_Input));
        Out=Pose(Linked,EGPD_Output);
    }
    if(Mesh && !SPSettings().Dynamics.IsEmpty()){
        Out=AddSecondary(AG,Out,Mesh);if(!Out)return false;
    }
    Link(Out,Pose(Root,EGPD_Input));
    if(!Good||!Compile(BP))return false;
    auto* Cls=CastChecked<UAnimBlueprintGeneratedClass>(BP->GeneratedClass);
    UE_LOG(LogTemp,Display,TEXT("SP_PANEL pose %s links=%d"),*BP->GetName(),Cls->GetLinkedAnimGraphNodeProperties().Num());
    return true;
}
UK2Node_CallFunction* Fn(UEdGraph* G,UClass* Cls,const TCHAR* Name,int X,int Y){
    UFunction* F=Cls->FindFunctionByName(FName(Name));
    if(!F){UE_LOG(LogTemp,Error,TEXT("SP_PANEL missing function: %s"),Name);Good=false;return nullptr;}
    return New<UK2Node_CallFunction>(G,X,Y,[&](auto* N){N->SetFromFunction(F);});
}
UEdGraphPin* Return(UEdGraphNode* FnNode){return Pin(FnNode,K::PN_ReturnValue,EGPD_Output);}
UEdGraphPin* Then(UEdGraphNode* N){return Pin(N,K::PN_Then,EGPD_Output);}
UEdGraphPin* Exec(UEdGraphNode* N){return Pin(N,K::PN_Execute);}
UK2Node_IfThenElse* Gate(UEdGraph* G,UEdGraphPin* Before,UEdGraphPin* Test,int X,int Y){
    auto* N=New<UK2Node_IfThenElse>(G,X,Y,[](auto*){});
    Link(Before,N->GetExecPin());Link(Test,N->GetConditionPin());
    return N;
}
UEdGraphPin* Valid(UEdGraph* G,UEdGraphPin* Val,int X,int Y){
    auto* N=Fn(G,UKismetSystemLibrary::StaticClass(),TEXT("IsValid"),X,Y);
    Link(Val,Pin(N,TEXT("Object")));
    return Return(N);
}
UEdGraphPin* AddVisibilityFollowers(UEdGraph* G,UEdGraphPin* Start,UEdGraphPin* Mesh,const FSPRoute& Route,int X,int Y){
    const int32 Count=Route.VisibilityFollowers.Num()*Route.LODs;
    if(Count<=0)return Start;
    auto* Seq=New<UK2Node_ExecutionSequence>(G,X,Y,[](auto*){});
    Link(Start,Exec(Seq));
    while(!Seq->GetThenPinGivenIndex(Count))Seq->AddInputPin();
    int32 BranchIndex=0;
    for(const auto& Pair:Route.VisibilityFollowers)for(int32 LOD=0;LOD<Route.LODs;++LOD){
        const int32 Row=Y+100+BranchIndex*180;
        auto* Source=Fn(G,USkinnedMeshComponent::StaticClass(),TEXT("IsMaterialSectionShown"),X+220,Row);
        Link(Seq->GetThenPinGivenIndex(BranchIndex),Exec(Source));Link(Mesh,Pin(Source,K::PN_Self));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Source,TEXT("MaterialID")),FString::FromInt(Pair.Value));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Source,TEXT("LODIndex")),FString::FromInt(LOD));
        auto* Target=Fn(G,USkinnedMeshComponent::StaticClass(),TEXT("IsMaterialSectionShown"),X+440,Row);
        Link(Then(Source),Exec(Target));Link(Mesh,Pin(Target,K::PN_Self));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Target,TEXT("MaterialID")),FString::FromInt(Pair.Key));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Target,TEXT("LODIndex")),FString::FromInt(LOD));
        auto* Changed=Fn(G,UKismetMathLibrary::StaticClass(),TEXT("NotEqual_BoolBool"),X+650,Row);
        Link(Return(Source),Pin(Changed,TEXT("A")));Link(Return(Target),Pin(Changed,TEXT("B")));
        auto* Need=Gate(G,Then(Target),Return(Changed),X+870,Row);
        auto* Show=Fn(G,USkinnedMeshComponent::StaticClass(),TEXT("ShowMaterialSection"),X+1100,Row);
        auto* ShowExec=Exec(Show);
        Link(Need->GetThenPin(),ShowExec);Link(Mesh,Pin(Show,K::PN_Self));Link(Return(Source),Pin(Show,TEXT("bShow")));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Show,TEXT("MaterialID")),FString::FromInt(Pair.Key));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Show,TEXT("SectionIndex")),FString::FromInt(Pair.Key));
        GetDefault<K>()->TrySetDefaultValue(*Pin(Show,TEXT("LODIndex")),FString::FromInt(LOD));
        ++BranchIndex;
    }
    return Seq->GetThenPinGivenIndex(Count);
}
bool MakeVisibilitySync(UAnimBlueprint* BP){
    UEdGraph* G=FBlueprintEditorUtils::FindEventGraph(BP);if(!G)return false;
    TArray<UEdGraphNode*> Old=G->Nodes;for(auto* N:Old)if(N)N->DestroyNode();
    auto* Event=New<UK2Node_Event>(G,-500,0,[](auto* N){
        N->EventReference.SetExternalMember(TEXT("BlueprintUpdateAnimation"),UAnimInstance::StaticClass());N->bOverrideFunction=true;
    });
    auto* Mesh=Fn(G,UAnimInstance::StaticClass(),TEXT("GetOwningComponent"),-260,200);
    auto* HasMesh=Gate(G,Then(Event),Valid(G,Return(Mesh),-100,180),0,0);
    auto* Done=AddVisibilityFollowers(G,HasMesh->GetThenPin(),Return(Mesh),SPSettings().Routes[SPSettings().Local],250,0);
    (void)Done;
    return Good&&Compile(BP)&&BP->GeneratedClass->IsFunctionImplementedInScript(TEXT("BlueprintUpdateAnimation"));
}
bool MakeBootstrap(UAnimBlueprint* BP,UClass* WidgetClass,bool Follow=false){
    const bool Silent=!SPSettings().HasControls();
    const FName Member(TEXT("SPView"));
    FEdGraphPinType Var;
    Var.PinCategory=K::PC_Object;
    // A UI class, method or field reference here forces the whole widget to load
    // while the game is still resolving the skeletal mesh and its dependencies.
    Var.PinSubCategoryObject=UUserWidget::StaticClass();
    FEdGraphPinType Flag;Flag.PinCategory=K::PC_Boolean;
    const FName Checked(TEXT("SPFramesToLookup"));
    FEdGraphPinType Count;Count.PinCategory=K::PC_Int;
    if(!FBlueprintEditorUtils::AddMemberVariable(BP,Checked,Count))return false;
    if(Follow){
        FEdGraphPinType Field=Var;Field.PinSubCategoryObject=USkeletalMeshComponent::StaticClass();
        if(!FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPFollowBody"),Field) ||
           !FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPFollowIndex"),Count))return false;
        Field.ContainerType=EPinContainerType::Array;Field.PinSubCategoryObject=UActorComponent::StaticClass();
        if(!FBlueprintEditorUtils::AddMemberVariable(BP,TEXT("SPFollowComponents"),Field))return false;
    }
    if(!Silent && !Follow){
        const auto& LocalRoute=SPSettings().Routes[SPSettings().Local];
        for(const auto& Rule:LocalRoute.Visibility){
            const bool Hidden=Rule.Value.ContainsByPredicate([](const auto& Test){return Test.Value>0;});
            if(!FBlueprintEditorUtils::AddMemberVariable(BP,SPMask(Rule.Key),Flag,Hidden?TEXT("true"):TEXT("false")))return false;
        }
        for(auto Prop:{FName(TEXT("TargetMesh")),SPPeer(SPSettings().Local)}){
            auto* Field=FindFProperty<FObjectPropertyBase>(WidgetClass,Prop);
            if(!Field||Field->PropertyClass!=USkeletalMeshComponent::StaticClass())return false;
        }
    }
    const FName Requested(TEXT("bSPPanelRequested"));
    if(!FBlueprintEditorUtils::AddMemberVariable(BP,Requested,Flag))return false;
    const FName Accepted(TEXT("bSPPeerAccepted"));
    if(!Silent && !Follow && !FBlueprintEditorUtils::AddMemberVariable(BP,Accepted,Flag))return false;
    if(!FBlueprintEditorUtils::AddMemberVariable(BP,Member,Var))return false;
    if(!Compile(BP))return false;
    UEdGraph* G=FBlueprintEditorUtils::FindEventGraph(BP);
    if(!G)return false;
    const K* S=CastChecked<K>(G->GetSchema());
    TArray<UEdGraphNode*> Old=G->Nodes;
    for(auto* N:Old)if(N)N->DestroyNode();
    auto* Get=S->SpawnVariableGetNode(FVector2D(-1750,350),G,Member,nullptr);
    auto* Current=Pin(Get,Member,EGPD_Output);
    auto* Component=Return(Fn(G,UAnimInstance::StaticClass(),TEXT("GetOwningComponent"),-1100,580));
    UEdGraphPin* Body=Component;
    UEdGraphPin* Begin=nullptr;
    if(Follow)Begin=SPFollowTarget(G,Component,Body);
    else{
        auto* Event=New<UK2Node_Event>(G,-1700,0,[](auto* N){
            N->EventReference.SetExternalMember(TEXT("BlueprintUpdateAnimation"),UAnimInstance::StaticClass());
            N->bOverrideFunction=true;
        });
        Begin=Then(Event);
    }
    auto* HasMesh=Gate(G,Begin,Valid(G,Body,-920,380),-650,0);
    auto* VisibilityStart=SPSettings().Routes.IsValidIndex(SPSettings().Local)
        ? AddVisibilityFollowers(G,Then(HasMesh),Body,SPSettings().Routes[SPSettings().Local],-650,0)
        : Then(HasMesh);
    auto* Visible=Fn(G,USceneComponent::StaticClass(),TEXT("IsVisible"),-680,240);
    Link(Body,Pin(Visible,K::PN_Self));
    auto* IfVisible=Gate(G,VisibilityStart,Return(Visible),-410,0);
    auto* CorrectSlot=IfVisible;
    if(!Silent){
        auto* Index=Fn(G,UPrimitiveComponent::StaticClass(),TEXT("GetMaterialIndex"),-430,380);
        Link(Body,Pin(Index,K::PN_Self));
        S->TrySetDefaultValue(*Pin(Index,TEXT("MaterialSlotName")),SPSettings().LocalFirst().FirstSlot);
        auto* Match=Fn(G,UKismetMathLibrary::StaticClass(),TEXT("EqualEqual_IntInt"),-150,230);
        Link(Return(Index),Pin(Match,TEXT("A")));
        S->TrySetDefaultValue(*Pin(Match,TEXT("B")),FString::FromInt(SPSettings().LocalFirst().Slots[0]));
        CorrectSlot=Gate(G,IfVisible->GetThenPin(),Return(Match),80,0);
    }
    // Each visible instance runs its own post process. Keep only one panel per mesh
    // in this world. Unbound hosts retry at low frequency even without key input.
    auto* Work=New<UK2Node_ExecutionSequence>(G,310,0,[](auto*){});
    Link(CorrectSlot->GetThenPin(),Exec(Work));
    auto* Existing=Gate(G,Work->GetThenPinGivenIndex(0),Valid(G,Current,350,-480),540,-250);
    auto* InViewport=Fn(G,UUserWidget::StaticClass(),TEXT("IsInViewport"),700,-410);
    Link(Current,Pin(InViewport,K::PN_Self));
    auto* Ready=Gate(G,Existing->GetThenPin(),Return(InViewport),990,-250);
    auto* Clear=S->SpawnVariableSetNode(FVector2D(1190,-150),G,Member,nullptr);
    Link(Ready->GetElsePin(),Exec(Clear));
    auto* PC=Fn(G,UGameplayStatics::StaticClass(),TEXT("GetPlayerController"),-40,620);
    auto* HasPlayer=Gate(G,Existing->GetElsePin(),Valid(G,Return(PC),210,350),420,0);
    if(!Silent && !Follow){
        auto* Forget=S->SpawnVariableSetNode(FVector2D(1390,-150),G,Accepted,nullptr);
        Link(Then(Clear),Exec(Forget));Link(Then(Forget),HasPlayer->GetExecPin());
    }else Link(Then(Clear),HasPlayer->GetExecPin());
    auto* Local=Fn(G,AController::StaticClass(),TEXT("IsLocalPlayerController"),420,700);
    Link(Return(PC),Pin(Local,K::PN_Self));
    auto* HasLocal=Gate(G,HasPlayer->GetThenPin(),Return(Local),680,0);
    auto Down=[&](const TCHAR* Key,int Y){
        auto* Check=Fn(G,APlayerController::StaticClass(),TEXT("IsInputKeyDown"),680,Y);
        Link(Return(PC),Pin(Check,K::PN_Self));
        S->TrySetDefaultValue(*Pin(Check,TEXT("Key")),SPPhysical(Key));
        return Return(Check);
    };
    auto Binary=[&](const TCHAR* Op,UEdGraphPin* A,UEdGraphPin* B,int X,int Y){
        auto* N=Fn(G,UKismetMathLibrary::StaticClass(),Op,X,Y);
        Link(A,Pin(N,TEXT("A")));Link(B,Pin(N,TEXT("B")));return Return(N);
    };
    UEdGraphPin* Any=Silent?nullptr:Down(*SPSettings().PanelKey,320);
    int32 Row=0;
    for(const auto& Item:SPSettings().Controls){Any=Binary(TEXT("BooleanOR"),Any,Down(*Item.Key,600+Row*180),985+Row*210,420);++Row;}
    auto* Tried=S->SpawnVariableGetNode(FVector2D(780,210),G,Checked,nullptr);
    auto* First=Fn(G,UKismetMathLibrary::StaticClass(),TEXT("LessEqual_IntInt"),970,210);
    Link(Pin(Tried,Checked,EGPD_Output),Pin(First,TEXT("A")));
    auto* Request=Gate(G,HasLocal->GetThenPin(),Silent?Return(First):Binary(TEXT("BooleanOR"),Any,Return(First),1170,210),1390,0);
    auto* Mark=S->SpawnVariableSetNode(FVector2D(1580,0),G,Checked,nullptr);
    Link(Request->GetThenPin(),Exec(Mark));S->TrySetDefaultValue(*Pin(Mark,Checked),TEXT("12"));
    auto* Dec=Fn(G,UKismetMathLibrary::StaticClass(),TEXT("Subtract_IntInt"),1350,470);
    Link(Pin(Tried,Checked,EGPD_Output),Pin(Dec,TEXT("A")));S->TrySetDefaultValue(*Pin(Dec,TEXT("B")),TEXT("1"));
    auto* Wait=S->SpawnVariableSetNode(FVector2D(1560,430),G,Checked,nullptr);
    Link(Request->GetElsePin(),Exec(Wait));Link(Return(Dec),Pin(Wait,Checked));
    // Resolve without an inline load. On a cold miss request the class once.
    // Completion only wakes the next update. That update rechecks the mesh,
    // player and world instead of retaining a component across the async load.
    auto* Path=Fn(G,UKismetSystemLibrary::StaticClass(),TEXT("MakeSoftClassPath"),1250,-800);
    S->TrySetDefaultValue(*Pin(Path,TEXT("PathString")),SPSettings().Widget+TEXT(".")+FPackageName::GetShortName(SPSettings().Widget)+TEXT("_C"));
    auto* Soft=Fn(G,UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassPathToSoftClassRef"),1450,-800);
    Link(Return(Path),Pin(Soft,TEXT("SoftClassPath")));
    auto* Resolve=Fn(G,UKismetSystemLibrary::StaticClass(),TEXT("Conv_SoftClassReferenceToClass"),1640,-800);
    Link(Return(Soft),Pin(Resolve,TEXT("SoftClass")));
    auto* Class=New<UK2Node_ClassDynamicCast>(G,1810,-540,[](auto* N){N->TargetType=UUserWidget::StaticClass();});
    Class->SetPurity(false);Link(Then(Mark),Class->GetExecPin());Link(Return(Resolve),Class->GetCastSourcePin());
    auto* Asked=S->SpawnVariableGetNode(FVector2D(1810,-1060),G,Requested,nullptr);
    auto* Once=Gate(G,Class->GetInvalidCastPin(),Pin(Asked,Requested,EGPD_Output),2040,-880);
    auto* Remember=S->SpawnVariableSetNode(FVector2D(2220,-880),G,Requested,nullptr);
    Link(Once->GetElsePin(),Exec(Remember));S->TrySetDefaultValue(*Pin(Remember,Requested),TEXT("true"));
    auto* Load=New<UK2Node_LoadAssetClass>(G,2450,-880,[](auto*){});
    Link(Then(Remember),Exec(Load));Link(Return(Soft),Pin(Load,TEXT("AssetClass")));
    auto* Wake=S->SpawnVariableSetNode(FVector2D(2680,-880),G,Checked,nullptr);
    Link(Pin(Load,K::PN_Completed,EGPD_Output),Exec(Wake));S->TrySetDefaultValue(*Pin(Wake,Checked),TEXT("0"));
    auto* Find=Fn(G,UWidgetBlueprintLibrary::StaticClass(),TEXT("GetAllWidgetsOfClass"),1770,0);
    Link(Class->GetValidCastPin(),Exec(Find));Link(Class->GetCastResultPin(),Pin(Find,TEXT("WidgetClass")));
    S->TrySetDefaultValue(*Pin(Find,TEXT("TopLevelOnly")),TEXT("true"));
    auto* Widgets=Pin(Find,TEXT("FoundWidgets"),EGPD_Output);
    auto* NonEmpty=New<UK2Node_CallArrayFunction>(G,1960,120,[](auto* N){N->SetFromFunction(UKismetArrayLibrary::StaticClass()->FindFunctionByName(TEXT("Array_IsNotEmpty")));});
    Link(Widgets,NonEmpty->GetTargetArrayPin());
    auto* Found=Gate(G,Then(Find),Return(NonEmpty),2170,0);
    auto* GetFirst=New<UK2Node_GetArrayItem>(G,2180,-200,[](auto*){});
    Link(Widgets,GetFirst->GetTargetArrayPin());
    auto* Reuse=S->SpawnVariableSetNode(FVector2D(2400,-180),G,Member,nullptr);
    Link(Found->GetThenPin(),Exec(Reuse));Link(GetFirst->GetResultPin(),Pin(Reuse,Member));
    // These fields belong only to the panel resolved above. No cast to its
    // generated class, cross-package Blueprint call or game-side class needed.
    auto SendMesh=[&](UEdGraphPin* In,UEdGraphPin* View,FName Field,int X,int Y){
        auto* Send=Fn(G,UKismetSystemLibrary::StaticClass(),TEXT("SetObjectPropertyByName"),X,Y);
        Link(In,Exec(Send));Link(View,Pin(Send,TEXT("Object")));
        S->TrySetDefaultValue(*Pin(Send,TEXT("PropertyName")),Field.ToString());
        Link(Body,Pin(Send,TEXT("Value")));return Then(Send);
    };
    // Several copies of one route can appear in one frame. Each keeps
    // reporting until the widget has actually applied its current selection.
    if(!Silent && !Follow){
        auto* AcceptedState=S->SpawnVariableGetNode(FVector2D(2480,-340),G,Accepted,nullptr);
        auto* Pending=Gate(G,Then(Reuse),Pin(AcceptedState,Accepted,EGPD_Output),2650,-180);
        Link(Ready->GetThenPin(),Exec(Pending));
        SendMesh(Pending->GetElsePin(),Current,SPPeer(SPSettings().Local),2890,-180);
    }
    // Menu and scene-capture meshes can tick without updating LastRenderTime.
    // Bootstrap silently. The widget still requires a live peer for input.
    auto* Owner=Fn(G,UActorComponent::StaticClass(),TEXT("GetOwner"),2150,360);
    Link(Body,Pin(Owner,K::PN_Self));
    auto* HasOwner=Gate(G,Found->GetElsePin(),Valid(G,Return(Owner),2410,360),2650,80);
    auto* OwnerHidden=New<UK2Node_VariableGet>(G,2640,460,[](auto* N){
        auto* Prop=FindFProperty<FProperty>(AActor::StaticClass(),TEXT("bHidden"));check(Prop);N->SetFromProperty(Prop,false,AActor::StaticClass());
    });
    Link(Return(Owner),Pin(OwnerHidden,K::PN_Self));
    auto* Start=Gate(G,HasOwner->GetThenPin(),Pin(OwnerHidden,TEXT("bHidden"),EGPD_Output),2850,120)->GetElsePin();
    if(!Silent && !Follow){
        // Section defaults are available before UI initialization or if it fails.
        // The panel sends only the resolved per-section flags to this mesh host.
        auto* Apply=New<UK2Node_ExecutionSequence>(G,1140,920,[](auto*){});
        Link(Work->GetThenPinGivenIndex(1),Exec(Apply));
        int OutIndex=0;
        auto Branch=[&](){if(OutIndex>=2)Apply->AddInputPin();return Apply->GetThenPinGivenIndex(OutIndex++);};
        for(const auto& Pair:SPSettings().Mirrors){
            int Y=1450+OutIndex*310;
            auto ReadMat=[&](int Id,int DX){
                auto* N=Fn(G,UPrimitiveComponent::StaticClass(),TEXT("GetMaterial"),DX,Y);
                Link(Body,Pin(N,K::PN_Self));S->TrySetDefaultValue(*Pin(N,TEXT("ElementIndex")),FString::FromInt(Id));return Return(N);
            };
            auto* Parent=ReadMat(Pair.Value,800);auto* Extra=ReadMat(Pair.Key,1000);
            auto* Changed=Binary(TEXT("NotEqual_ObjectObject"),Parent,Extra,1250,Y);
            auto* Different=Gate(G,Branch(),Binary(TEXT("BooleanAND"),Valid(G,Parent,1100,Y+130),Changed,1450,Y),1670,Y);
            auto* Assign=Fn(G,UPrimitiveComponent::StaticClass(),TEXT("SetMaterial"),1920,Y);
            Link(Different->GetThenPin(),Exec(Assign));Link(Body,Pin(Assign,K::PN_Self));
            Link(Parent,Pin(Assign,TEXT("Material")));S->TrySetDefaultValue(*Pin(Assign,TEXT("ElementIndex")),FString::FromInt(Pair.Key));
        }
        for(const auto& Rule:SPSettings().Routes[SPSettings().Local].Visibility){
            const int32 Slot=Rule.Key;
            int Y=1450+OutIndex*310;
            auto* ReadMask=S->SpawnVariableGetNode(FVector2D(800,Y+100),G,SPMask(Slot),nullptr);
            auto* Hidden=Pin(ReadMask,SPMask(Slot),EGPD_Output);
            auto* Wanted=Fn(G,UKismetMathLibrary::StaticClass(),TEXT("Not_PreBool"),1140,Y+100);Link(Hidden,Pin(Wanted,TEXT("A")));
            auto* Read=Fn(G,USkinnedMeshComponent::StaticClass(),TEXT("IsMaterialSectionShown"),1250,Y);
            Link(Branch(),Exec(Read));Link(Body,Pin(Read,K::PN_Self));
            S->TrySetDefaultValue(*Pin(Read,TEXT("MaterialID")),FString::FromInt(Slot));
            auto* Need=Gate(G,Then(Read),Binary(TEXT("EqualEqual_BoolBool"),Return(Read),Hidden,1500,Y+120),1700,Y);
            auto* Chain=Need->GetThenPin();
            for(int L=0;L<SPSettings().LODs;++L){
                auto* Show=Fn(G,USkinnedMeshComponent::StaticClass(),TEXT("ShowMaterialSection"),1920+L*250,Y);
                Link(Chain,Exec(Show));Link(Body,Pin(Show,K::PN_Self));Link(Return(Wanted),Pin(Show,TEXT("bShow")));
                S->TrySetDefaultValue(*Pin(Show,TEXT("MaterialID")),FString::FromInt(Slot));
                S->TrySetDefaultValue(*Pin(Show,TEXT("SectionIndex")),FString::FromInt(Slot));
                S->TrySetDefaultValue(*Pin(Show,TEXT("LODIndex")),FString::FromInt(L));Chain=Then(Show);
            }
        }
    }
    auto* Create=Fn(G,UWidgetBlueprintLibrary::StaticClass(),TEXT("Create"),735,0);
    Link(Class->GetCastResultPin(),Pin(Create,TEXT("WidgetType")));
    Link(Start,Exec(Create));Link(Return(PC),Pin(Create,TEXT("OwningPlayer")));
    auto* Created=Gate(G,Then(Create),Valid(G,Return(Create),1090,280),1250,0);
    auto* Store=S->SpawnVariableSetNode(FVector2D(1510,0),G,Member,nullptr);
    Link(Silent?Created->GetThenPin():SendMesh(Created->GetThenPin(),Return(Create),TEXT("TargetMesh"),1300,0),Exec(Store));
    Link(Return(Create),Pin(Store,Member));
    auto* Add=Fn(G,UUserWidget::StaticClass(),TEXT("AddToViewport"),1790,0);
    Link(Then(Store),Exec(Add));
    Link(Return(Create),Pin(Add,K::PN_Self));
    S->TrySetDefaultValue(*Pin(Add,TEXT("ZOrder")),Silent?TEXT("-1"):TEXT("1750"));
    if(!Good||!Compile(BP))return false;
    return BP->GeneratedClass->IsFunctionImplementedInScript(Follow?TEXT("BlueprintInitializeAnimation"):TEXT("BlueprintUpdateAnimation"));
}

bool MakeFollowers(USkeleton* Skel,UClass* Widget){
    if(!Widget)return false;
    for(const auto& Path:SPSettings().Followers){
        auto* Factory=NewObject<UAnimBlueprintFactory>();
        Factory->TargetSkeleton=Skel;Factory->ParentClass=UAnimInstance::StaticClass();
        auto* Entry=Cast<UAnimBlueprint>(Factory->FactoryCreateNew(UAnimBlueprint::StaticClass(),CreatePackage(*Path),
            TEXT("ABP_SPFollowEntry"),RF_Public|RF_Standalone,nullptr,GWarn));
        if(!Entry)return false;
        FAssetRegistryModule::AssetCreated(Entry);
        if(!MakePose(Entry,nullptr)||!MakeBootstrap(Entry,Widget,true)||!Save(Entry))return false;
    }
    return true;
}
}

USPPanelCommandlet::USPPanelCommandlet()
{
    IsEditor = true;
    IsServer = false;
    IsClient = false;
    LogToConsole = true;
    ShowErrorCount = true;
}
int32 USPPanelCommandlet::Main(const FString& Params)
{
    UE_LOG(LogTemp,Display,TEXT("SP_PANEL Builder ready"));
    using namespace SPF;
    auto& Config=SPSettings(); if(!Config.Load())return 2;

    const TCHAR* OutPath=*Config.Host;
    const TCHAR* OutName=TEXT("ABP_CloakHost");
    USkeletalMesh* Mesh=LoadObject<USkeletalMesh>(nullptr,*(Config.Mesh+TEXT(".")+FPackageName::GetShortName(Config.Mesh)));
    if(!Mesh||!Mesh->GetSkeleton())return 3;
    UAnimBlueprint* Parent=nullptr;
    if(!Config.Post.IsEmpty()){
        Parent=LoadObject<UAnimBlueprint>(nullptr,*(Config.Post+TEXT(".")+FPackageName::GetShortName(Config.Post)));
        if(!Parent)return 3;
    }
    if(Config.ReuseHost){
        auto* Existing=Cast<UAnimBlueprintGeneratedClass>(LoadClass<UAnimInstance>(nullptr,*(Config.Host+TEXT(".ABP_CloakHost_C"))));
        if(!Existing || Existing->GetTargetSkeleton()!=Mesh->GetSkeleton() ||
           !Existing->IsFunctionImplementedInScript(TEXT("BlueprintUpdateAnimation")))return 9;
        Mesh->SetPostProcessAnimBlueprint(Existing);
        Mesh->PostEditChange();
        if(!Save(Mesh))return 10;
        if(!Config.Followers.IsEmpty() && !MakeFollowers(Mesh->GetSkeleton(),
            LoadClass<UUserWidget>(nullptr,*(Config.Widget+TEXT(".")+FPackageName::GetShortName(Config.Widget)+TEXT("_C")))))return 11;
        UE_LOG(LogTemp,Display,TEXT("SP_PANEL SHARED %s %s"),*Config.Mesh,*Config.Host);
        return 0;
    }
    if(Parent && (!MakePose(Parent,nullptr)||!Save(Parent)))return 4;
    UClass* WBP=nullptr;
    const bool LocalHasVisibilityFollowers=Config.Routes.IsValidIndex(Config.Local) && !Config.Routes[Config.Local].VisibilityFollowers.IsEmpty();
    const bool HasVisibilityFollowers=Config.HasVisibilityFollowers();
    if(!Config.HasControls() && (Config.HasDynamics() || HasVisibilityFollowers)){
        WBP=SPBuildPanel();
        if(!WBP)return 5;
    }else if(Config.HasControls()){
        WBP=Config.ReuseWidget?LoadClass<UUserWidget>(nullptr,*(Config.Widget+TEXT(".WBP_Cloak_C"))):SPBuildPanel();
        if(!WBP||(!Config.ReuseWidget&&!SPBuildDisk(WBP)))return 5;
    }
    auto* Fac=NewObject<UAnimBlueprintFactory>();
    Fac->TargetSkeleton=Mesh->GetSkeleton();Fac->ParentClass=UAnimInstance::StaticClass();
    UFactory* Factory=Fac;
    auto* Host=Cast<UAnimBlueprint>(Factory->FactoryCreateNew(UAnimBlueprint::StaticClass(),CreatePackage(OutPath),FName(OutName),RF_Public|RF_Standalone,nullptr,GWarn));
    if(!Host)return 6;
    FAssetRegistryModule::AssetCreated(Host);
    // UE supplies the input pose to the post-process instance. Without a
    // source post-process graph, link that input directly to the root.
    UClass* Source=Parent?Parent->GeneratedClass.Get():nullptr;
    if(!MakePose(Host,Source,Mesh) ||
       (WBP && !MakeBootstrap(Host,WBP)) ||
       (!WBP && LocalHasVisibilityFollowers && !MakeVisibilitySync(Host)) || !Save(Host))return 7;
    if(!Config.Followers.IsEmpty() && !MakeFollowers(Mesh->GetSkeleton(),WBP))return 11;
    Mesh->SetPostProcessAnimBlueprint(Host->GeneratedClass.Get());
    Mesh->PostEditChange();
    if(!Save(Mesh))return 8;
    if(LocalHasVisibilityFollowers)UE_LOG(LogTemp,Display,TEXT("SP_PANEL VISIBILITY_SYNC slots=%d"),Config.Routes[Config.Local].VisibilityFollowers.Num());
    UE_LOG(LogTemp,Display,TEXT("SP_PANEL HOST SAVED %s / %s"),*Host->GeneratedClass->GetPathName(),*GetPathNameSafe(WBP));
    return 0;
}
